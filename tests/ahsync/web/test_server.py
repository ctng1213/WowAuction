"""Tests for ahsync/web/server.py: the dashboard's endpoints and Security rules (SPEC §3.5, SEC1-SEC7)."""
from __future__ import annotations

import http.client
import json
import sqlite3
import logging
import re
import time
from dataclasses import dataclass, field

import pytest

from ahsync.config import Config, MarketSources
from ahsync.engine.views import (COLUMN_HELP, MARKET_COLUMNS, CraftInput, DisenchantInput, craft_money, craft_row,
                                 disenchant_row, market_activity)
from ahsync.db.sqlite import Database
from ahsync.engine.do_next_view import DoNextInputs, render, stage
from ahsync.web.server import (INDEX_HTML, MAX_BODY_BYTES, PAGES, TOKEN_HEADER, TOKEN_PLACEHOLDER, AppHooks,
                               DashboardApp, new_token, open_server_db, start_dashboard, stop_dashboard)
from tests.support import mockup_export as mx
from tests.support.fake_clock import FakeClock

M, OTHER = "forever.pvp.horde.us", "forever.pvp.alliance.us"
AHF_PRIMARY = {M: MarketSources(primary="ahf"), OTHER: MarketSources(primary="ahf")}   # these tests predate M19
KEY = "ak_live_SECRET_9f8e7d6c5b4a"
BUILT = 1_792_150_000_000


@dataclass
class Refreshes:
    """Counts refresh requests (stands in for the scheduler's hook)."""

    calls: list[int] = field(default_factory=list)

    def __call__(self) -> None:
        """Record one request."""
        self.calls.append(1)


@dataclass
class Reply:
    """One HTTP reply as the tests see it."""

    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict:
        """Decode the body as JSON."""
        return json.loads(self.body.decode("utf-8"))


def de_row() -> dict:
    """One Disenchant row, built by the engine exactly as the full refresh will."""
    pair = market_activity(0.92, 86, 48, "ahf", 93)
    return disenchant_row(DisenchantInput(4567, "Bandit Cinch", 2, 18, 300, (("Strange Dust", 1.6),), 912.0,
                                          pair, 20 * 60_000), 314_000)


def craft_row_example() -> dict:
    """One Craft row, built by the engine."""
    pair = market_activity(0.65, 64, 5, "ahf", 6)
    cells = craft_money(1, 4200, {}, {})
    return craft_row(CraftInput(11479, "Transmute: Iron to Gold", 2, "Alchemy", "Brugan (Alchemy 225)", "AH", 1, cells, 4200,
                                9500.0, 1855.0, pair, "ready", "Buys 1 Iron Bar on the AH"), 314_000)


@pytest.fixture
def db(tmp_path):
    """A fresh database, opened as AHSync does."""
    database = Database.open(tmp_path / "ahsync.db", FakeClock().now_ms(), None)
    yield database
    database.close()


def publish(db: Database, page: str, market: str, body: dict, built_ms: int = BUILT) -> None:
    """Publish one page's payload the way a full refresh does (stage, then swap)."""
    with db.transaction():
        db.stage_view(page, market, body, built_ms)
    db.publish_refresh([market])


def add_action(db: Database, action_id: str, status: str = "pending") -> None:
    """Insert a plan action."""
    with db.transaction():
        db.conn.execute("INSERT INTO actions(action_id, status) VALUES (?, ?)", (action_id, status))


def action_status(db: Database, action_id: str) -> str:
    """Read a plan action's status."""
    return db.conn.execute("SELECT status FROM actions WHERE action_id = ?", (action_id,)).fetchone()[0]


@pytest.fixture
def refreshes():
    """The injected refresh hook."""
    return Refreshes()


@pytest.fixture
def app(db, refreshes):
    """An app on port 8765, called directly (no socket)."""
    config = Config(markets=(M, OTHER), api_key=KEY, sources=AHF_PRIMARY)
    return DashboardApp(db, config, FakeClock(), refreshes, token="tok-123", port=8765)


GOOD = {"Host": "127.0.0.1:8765"}


def write_headers(token: str = "tok-123", origin: str = "http://127.0.0.1:8765", host: str = "127.0.0.1:8765") -> dict:
    """Headers of a well-formed write from the dashboard page."""
    return {"Host": host, "Origin": origin, TOKEN_HEADER: token, "Content-Type": "application/json"}


# ---------------------------------------------------------------- live server

@pytest.fixture
def live(tmp_path, refreshes):
    """A real server on an ephemeral 127.0.0.1 port, with its own thread-safe connection."""
    Database.open(tmp_path / "ahsync.db", FakeClock().now_ms(), None).close()
    server_db = open_server_db(tmp_path / "ahsync.db")
    config = Config(markets=(M, OTHER), api_key=KEY, sources=AHF_PRIMARY)
    app = DashboardApp(server_db, config, FakeClock(), refreshes, token=new_token(), port=0)
    server = start_dashboard(app, 0)
    yield app
    stop_dashboard(server)
    server_db.close()


def send(app: DashboardApp, method: str, target: str, headers: dict | None = None, body: bytes = b"") -> Reply:
    """Send one real HTTP request to a live app (Host defaults to 127.0.0.1:<port>)."""
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    try:
        sent = {"Host": f"127.0.0.1:{app.port}", **(headers or {})}
        conn.request(method, target, body=body or None, headers=sent)
        response = conn.getresponse()
        return Reply(response.status, {k.lower(): v for k, v in response.getheaders()}, response.read())
    finally:
        conn.close()


def live_write(app: DashboardApp, path: str, payload: dict, **overrides: str) -> Reply:
    """A real POST from the dashboard page, with any header overridden."""
    origin = f"http://127.0.0.1:{app.port}"
    headers = {"Origin": origin, TOKEN_HEADER: app.token, "Content-Type": "application/json", **overrides}
    headers = {k: v for k, v in headers.items() if v is not None}
    return send(app, "POST", path, headers, json.dumps(payload).encode())


# ---------------------------------------------------------------- SEC scenarios

def test_SEC1_skip_with_the_right_token_and_origin_is_accepted(live):
    add_action(live.db, "a1")
    reply = live_write(live, "/api/skip", {"action_id": "a1"})
    assert reply.status == 200 and reply.json() == {"skipped": True}
    assert action_status(live.db, "a1") == "skipped"


def test_SEC1_the_localhost_origin_is_accepted_too(app, db):
    add_action(db, "a1")
    reply = app.handle("POST", "/api/skip", write_headers(host="localhost:8765", origin="http://localhost:8765"),
                       b'{"action_id": "a1"}')
    assert reply.status == 200 and action_status(db, "a1") == "skipped"


def test_SEC2_a_foreign_origin_gets_403_and_is_logged_without_the_token(live, caplog):
    add_action(live.db, "a1")
    with caplog.at_level(logging.WARNING, logger="ahsync.web"):
        reply = live_write(live, "/api/skip", {"action_id": "a1"}, Origin="https://evil.example")
    assert reply.status == 403 and reply.json()["error"] == "bad_origin"
    assert action_status(live.db, "a1") == "pending"
    assert "evil.example" in caplog.text and live.token not in caplog.text


def test_SEC2_origin_must_match_the_host_used(app, db, refreshes):
    for origin in ("", "null", "http://127.0.0.1:9999", "https://127.0.0.1:8765", "http://localhost:8765"):
        reply = app.handle("POST", "/api/refresh", write_headers(origin=origin))
        assert reply.status == 403, origin
    assert refreshes.calls == []


def test_SEC3_a_write_without_the_token_gets_403(live, caplog):
    add_action(live.db, "a1")
    with caplog.at_level(logging.WARNING, logger="ahsync.web"):
        reply = live_write(live, "/api/skip", {"action_id": "a1"}, **{TOKEN_HEADER: None})
        refresh = live_write(live, "/api/refresh", {}, **{TOKEN_HEADER: None})
    assert reply.status == 403 and refresh.status == 403
    assert action_status(live.db, "a1") == "pending" and live.request_refresh.calls == []
    assert "missing token" in caplog.text


def test_SEC3_a_wrong_token_gets_403_and_is_not_logged(app, db, caplog):
    add_action(db, "a1")
    with caplog.at_level(logging.WARNING, logger="ahsync.web"):
        reply = app.handle("POST", "/api/skip", write_headers(token="guess-456"), b'{"action_id": "a1"}')
    assert reply.status == 403 and action_status(db, "a1") == "pending"
    assert "wrong token" in caplog.text and "guess-456" not in caplog.text and "tok-123" not in caplog.text


def test_SEC4_a_rebinding_host_gets_403_with_no_data(live):
    publish(live.db, "craft", M, {"rows": [craft_row_example()], "hidden": 0})
    add_action(live.db, "a1")
    evil = {"Host": f"evil.example:{live.port}"}
    for method, target in (("GET", "/"), ("GET", "/api/markets"), ("GET", f"/api/views/craft?market={M}"),
                           ("GET", "/nope"), ("POST", "/api/skip")):
        reply = live_write(live, target, {"action_id": "a1"}, **evil) if method == "POST" else \
            send(live, method, target, evil)
        assert reply.status == 403, target
        assert reply.json() == {"error": "bad_host"}
        assert live.token.encode() not in reply.body and b"Transmute" not in reply.body and M.encode() not in reply.body
    assert action_status(live.db, "a1") == "pending"


def test_SEC4_only_the_two_loopback_names_with_this_port_pass(app):
    for host in ("127.0.0.1:8765", "localhost:8765"):
        assert app.handle("GET", "/api/markets", {"Host": host}).status == 200
    for host in ("", "127.0.0.1", "localhost", "127.0.0.1:8766", "LOCALHOST:8765", "[::1]:8765", "0.0.0.0:8765"):
        assert app.handle("GET", "/api/markets", {"Host": host}).status == 403, host


def test_SEC5_get_on_skip_is_405_and_changes_nothing(live, refreshes):
    add_action(live.db, "a1")
    skip = send(live, "GET", "/api/skip?id=a1")
    refresh = send(live, "GET", "/api/refresh")
    assert skip.status == 405 and refresh.status == 405 and skip.headers["allow"] == "POST"
    assert action_status(live.db, "a1") == "pending" and refreshes.calls == []


def test_SEC6_no_cors_header_and_no_secret_in_any_response(live, tmp_path):
    publish(live.db, "disenchant", M, {"rows": [de_row()], "hidden": 1})
    add_action(live.db, "a1")
    replies = [
        send(live, "GET", "/"), send(live, "GET", "/api/markets"), send(live, "GET", f"/api/views/disenchant?market={M}"),
        send(live, "GET", f"/api/views/craft?market={M}"), send(live, "GET", "/api/views/nope"),
        send(live, "GET", "/api/views/craft?market=forever.rp.alliance.us"), send(live, "GET", "/api/skip"),
        send(live, "OPTIONS", "/api/skip", {"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}),
        send(live, "PUT", "/api/skip"), send(live, "DELETE", "/"), send(live, "GET", "/", {"Host": "evil.example"}),
        live_write(live, "/api/skip", {"action_id": "a1"}), live_write(live, "/api/skip", {"bad": 1}),
        live_write(live, "/api/refresh", {}), live_write(live, "/api/refresh", {}, Origin="https://evil.example"),
        live_write(live, "/api/refresh", {}, **{TOKEN_HEADER: "old"}),
        send(live, "POST", "/api/skip", {"Content-Length": str(MAX_BODY_BYTES + 1)}),
    ]
    assert {r.status for r in replies} >= {200, 202, 400, 403, 404, 405, 413}
    for reply in replies:
        assert not any(name.startswith("access-control-") for name in reply.headers), reply.headers
        assert KEY.encode() not in reply.body
        assert str(tmp_path).encode() not in reply.body and str(tmp_path.as_posix()).encode() not in reply.body
        assert b"ahsync.db" not in reply.body


def test_SEC7_a_restart_makes_a_new_token_and_old_pages_are_told_to_reload(db, refreshes):
    config = Config(markets=(M,))
    first = DashboardApp(db, config, FakeClock(), refreshes, token=new_token(), port=8765)
    page = first.handle("GET", "/", GOOD).body.decode()
    old_token = first.token
    assert f'content="{old_token}"' in page

    restarted = DashboardApp(db, config, FakeClock(), refreshes, token=new_token(), port=8765)
    assert restarted.token != old_token
    reply = restarted.handle("POST", "/api/refresh", write_headers(token=old_token))
    assert reply.status == 403
    assert json.loads(reply.body) == {"error": "bad_token", "reload": True,
                                      "message": "AHSync was restarted: reload this page."}
    assert refreshes.calls == []
    assert "reload this page" in page                    # the page shows the reload prompt on that answer


# ---------------------------------------------------------------- endpoints

def test_index_serves_the_page_with_this_runs_token(app):
    reply = app.handle("GET", "/", GOOD)
    html = reply.body.decode()
    assert reply.status == 200 and reply.content_type.startswith("text/html")
    assert 'name="ahsync-token" content="tok-123"' in html and TOKEN_PLACEHOLDER not in html
    assert TOKEN_PLACEHOLDER in INDEX_HTML.read_text(encoding="utf-8")


def test_index_has_every_page_in_the_mockup_order_and_loads_nothing_external(app):
    html = app.handle("GET", "/", GOOD).body.decode()
    names = ["Portfolio", "Today", "Week", "On the AH", "Disenchant", "Craft", "Flip", "Gathering", "Inventory",
             "History", "Rules", "Characters", "Status"]
    order = html[html.index("const ORDER = "):]                     # column lists name 'Status' too
    positions = [order.index(f"['{name}', ") for name in names]
    assert positions == sorted(positions)
    assert "<script src" not in html and "<link" not in html and "@import" not in html
    assert "Coming in a later milestone" in html


def test_every_live_table_has_the_market_columns_in_order_and_every_header_a_tooltip(app):
    html = app.handle("GET", "/", GOOD).body.decode()
    market = re.search(r"const MARKET_COLS = (\[.*?\]);\n", html).group(1)
    assert re.findall(r"\['([^']+)', 1, '(\w+)'\]", market) == [(h, c) for h, c in MARKET_COLUMNS]
    live = html[html.index("const LIVE = {"):html.index("// ---------- state")]
    tables = re.findall(r"cols: (\[.*?\]),\n\s*row:", live, re.S)
    market_tables = [cols for cols in tables if "'When'" not in cols]                  # History lists events, not items
    assert len(market_tables) == 5 and all("...MARKET_COLS" in cols for cols in market_tables)   # flip, on the AH, inventory, DE, craft
    headers = set(re.findall(r"\['([^']+)', [01], ", live + market))
    assert headers - set(COLUMN_HELP) == set()        # SPEC §3.5: every column header has a tooltip


def test_markets_come_from_the_config(app):
    reply = app.handle("GET", "/api/markets", GOOD)
    assert reply.status == 200 and json.loads(reply.body) == {"markets": [M, OTHER], "default": M}


def test_views_before_the_first_refresh_say_so(app):
    for page in ("disenchant", "craft"):
        reply = app.handle("GET", f"/api/views/{page}?market={M}", GOOD)
        assert reply.status == 404 and json.loads(reply.body) == {"error": "no_refresh_yet"}


def test_views_serve_the_stored_payload_as_is(app, db):
    rows = {"rows": [de_row()], "hidden": 2}
    publish(db, "disenchant", M, rows)
    reply = app.handle("GET", f"/api/views/disenchant?market={M}", GOOD)
    assert reply.status == 200
    assert json.loads(reply.body) == {"built": BUILT, "prices_newer": False, "credit": None,
                                         "data": json.loads(json.dumps(rows))}
    row = json.loads(reply.body)["data"]["rows"][0]
    assert row["chance"] == "92%" and row["dot"] == "high" and row["sort"]["profit"] == 612


def test_views_pick_the_requested_market_or_the_default(app, db):
    publish(db, "craft", M, {"rows": [craft_row_example()], "hidden": 0}, built_ms=1)
    publish(db, "craft", OTHER, {"rows": [], "hidden": 0}, built_ms=2)
    assert json.loads(app.handle("GET", f"/api/views/craft?market={OTHER}", GOOD).body)["built"] == 2
    assert json.loads(app.handle("GET", "/api/views/craft", GOOD).body)["built"] == 1
    assert json.loads(app.handle("GET", "/api/views/craft?market=", GOOD).body)["built"] == 1


def test_views_of_an_unconfigured_market_are_404(app):
    reply = app.handle("GET", "/api/views/craft?market=forever.rp.alliance.us", GOOD)
    assert reply.status == 404 and json.loads(reply.body) == {"error": "unknown_market"}


def test_every_contract_page_is_routed_and_unknown_pages_are_404(app):
    assert set(PAGES) == {"portfolio", "disenchant", "craft", "today", "week", "on_ah", "flip", "movers", "gathering",
                          "cooldowns", "inventory", "history", "rules", "characters", "status"}
    for page in PAGES:
        if page != "status":                      # built on request, never "no refresh yet"
            assert json.loads(app.handle("GET", f"/api/views/{page}", GOOD).body) == {"error": "no_refresh_yet"}
    for target in ("/api/views/nope", "/api/views/", "/api/views", "/index.html", "/api", "/../data/ahsync.db"):
        reply = app.handle("GET", target, GOOD)
        assert reply.status == 404 and json.loads(reply.body) == {"error": "not_found"}, target


def test_status_is_built_on_request_and_never_shows_the_key(app, db):
    with db.transaction():
        db.set_status("realm:X", "warn", "unknown_realm", {"realm": "X", "faction": "Horde"}, BUILT)
    reply = app.handle("GET", "/api/views/status", GOOD)
    body = json.loads(reply.body)
    assert reply.status == 200 and body["built"] == FakeClock().now_ms()
    assert [a["title"] for a in body["data"]["alerts"]] == ["No AHF prices yet", "No AHF prices yet",
                                                            "Realm not mapped to a market"]
    assert [c["title"] for c in body["data"]["cards"]] == [M, OTHER, "API", "Characters", "Storage"]
    assert KEY not in reply.body.decode()


def test_status_says_busy_when_the_database_cant_be_read(app, db):
    db.conn.close()
    reply = app.handle("GET", "/api/views/status", GOOD)
    assert reply.status == 503 and json.loads(reply.body) == {"error": "database_busy"}


def test_post_on_a_read_endpoint_is_405(app):
    for target in ("/", "/api/markets", "/api/views/craft"):
        reply = app.handle("POST", target, write_headers())
        assert reply.status == 405 and dict(reply.headers)["Allow"] == "GET"


def test_refresh_now_calls_the_hook_and_returns_202(app, refreshes):
    reply = app.handle("POST", "/api/refresh", write_headers())
    assert reply.status == 202 and json.loads(reply.body) == {"queued": True}
    assert refreshes.calls == [1]


def test_skip_reports_whether_an_open_action_changed(app, db):
    add_action(db, "a1")
    add_action(db, "a2", "done")
    assert json.loads(app.handle("POST", "/api/skip", write_headers(), b'{"action_id": "a1"}').body) == {"skipped": True}
    assert json.loads(app.handle("POST", "/api/skip", write_headers(), b'{"action_id": "a2"}').body) == {"skipped": False}
    assert db.conn.execute("SELECT done_at FROM actions WHERE action_id = 'a1'").fetchone()[0] == FakeClock().now_ms()


def test_skip_with_a_bad_body_is_400(app, db):
    add_action(db, "a1")
    for body in (b"", b"not json", b"[1]", b'{"action_id": 7}', b'{"action_id": ""}', b"\xff"):
        assert app.handle("POST", "/api/skip", write_headers(), body).status == 400, body
    assert action_status(db, "a1") == "pending"


def test_a_database_error_degrades_to_503(app, db):
    db.close()
    view = app.handle("GET", "/api/views/craft", GOOD)
    skip = app.handle("POST", "/api/skip", write_headers(), b'{"action_id": "a1"}')
    assert view.status == 503 and skip.status == 503 and json.loads(view.body) == {"error": "database_busy"}


def test_live_server_binds_loopback_only_and_serves_the_page(live):
    reply = send(live, "GET", "/")
    assert reply.status == 200 and live.token.encode() in reply.body
    assert reply.headers["cache-control"] == "no-store" and reply.headers["x-content-type-options"] == "nosniff"


def test_live_server_reads_what_the_main_connection_published(live, tmp_path):
    main_db = Database.open(tmp_path / "ahsync.db", FakeClock().now_ms(), None)
    try:
        assert send(live, "GET", f"/api/views/craft?market={M}").status == 404
        publish(main_db, "craft", M, {"rows": [craft_row_example()], "hidden": 0})
        reply = send(live, "GET", f"/api/views/craft?market={M}")
        assert reply.status == 200 and reply.json()["data"]["rows"][0]["product"] == "Transmute: Iron to Gold"
    finally:
        main_db.close()


def test_new_tokens_are_long_and_different():
    tokens = {new_token() for _ in range(5)}
    assert len(tokens) == 5 and all(len(t) >= 40 for t in tokens)


# ---------------------------------------------------------------- robustness (security review)

def test_FM28_a_stalled_client_blocks_neither_other_requests_nor_stopping(tmp_path, refreshes):
    import socket
    import time
    Database.open(tmp_path / "ahsync.db", FakeClock().now_ms(), None).close()
    server_db = open_server_db(tmp_path / "ahsync.db")
    app = DashboardApp(server_db, Config(markets=(M,)), FakeClock(), refreshes, token=new_token(), port=0)
    server = start_dashboard(app, 0)
    stalled = socket.create_connection(("127.0.0.1", app.port))
    stalled.sendall(b"GET / HTTP/1.1\r\n")                # half a request, then silence
    started = time.monotonic()
    reply = send(app, "GET", "/api/markets", {"Host": f"127.0.0.1:{app.port}"})
    assert reply.status == 200 and time.monotonic() - started < 2
    started = time.monotonic()
    stop_dashboard(server)
    assert time.monotonic() - started < 2
    stalled.close()
    server_db.close()


def test_FM29_a_corrupt_stored_page_is_a_503_not_a_dropped_connection(app, db):
    with db.transaction():
        db.conn.execute("INSERT INTO views(page, market, body, built) VALUES ('craft', ?, '{not json', 1)", (M,))
    reply = app.handle("GET", "/api/views/craft", GOOD, b"")
    assert reply.status == 503 and json.loads(reply.body) == {"error": "bad_view"}


def test_preflight_and_head_get_no_cors_and_keep_the_safety_headers(live):
    import http.client
    for method in ("OPTIONS", "HEAD"):
        conn = http.client.HTTPConnection("127.0.0.1", live.port, timeout=5)
        conn.request(method, "/api/skip", headers={"Host": f"127.0.0.1:{live.port}",
                                                     "Origin": "https://evil.example",
                                                     "Access-Control-Request-Method": "POST"})
        reply = conn.getresponse()
        reply.read()
        headers = {k.lower(): v for k, v in reply.getheaders()}
        conn.close()
        assert reply.status in (405, 501)
        assert not any(k.startswith("access-control-") for k in headers)
        assert headers.get("x-content-type-options") == "nosniff" and headers.get("cache-control") == "no-store"
        assert headers.get("server") == "AHSync"


def test_an_oversized_body_is_refused(live):
    reply = live_write(live, "/api/skip", {"action_id": "x" * 5000})
    assert reply.status == 413


def test_SEC27_a_4_mb_body_always_gets_a_readable_413_and_a_huge_declared_one_is_not_waited_for(live):
    for _ in range(20):
        assert send(live, "POST", "/api/skip", {"Content-Type": "application/json"}, b"x" * (4 * 1024 * 1024)).status == 413
    conn = http.client.HTTPConnection("127.0.0.1", live.port, timeout=5)
    conn.putrequest("POST", "/api/skip", skip_host=True)
    conn.putheader("Host", f"127.0.0.1:{live.port}")
    conn.putheader("Content-Length", str(100 * 1024 * 1024))
    conn.endheaders()
    assert conn.getresponse().status == 413                                 # answered before any body arrives
    conn.close()
    started = time.monotonic()
    declared = send(live, "POST", "/api/skip", {"Content-Length": str(1024 * 1024)})      # declared, never sent
    assert declared.status == 413 and time.monotonic() - started < 3


def test_SEC8_rule_is_stored_from_the_dashboard_and_checked_like_every_write(app, db, monkeypatch):
    from ahsync.web import server as server_module
    replans, exports = [], []
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [])
    monkeypatch.setattr(server_module, "export_plan", lambda *a: exports.append(a) or True)
    reply = app.handle("POST", "/api/rule", write_headers(), b'{"key": 2318, "rule": "keep"}')
    assert reply.status == 200 and json.loads(reply.body) == {"set": True}
    assert db.conn.execute("SELECT rule, source FROM item_rules WHERE key = 2318").fetchall() == [("keep", "dashboard")]
    assert len(replans) == 1 and len(exports) == 1                                  # re-planned, plan file rewritten
    assert app.handle("POST", "/api/rule", write_headers(), b'{"key": 2318, "rule": "maybe"}').status == 400
    assert app.handle("POST", "/api/rule", write_headers(), b'{"rule": "keep"}').status == 400
    assert app.handle("POST", "/api/rule", write_headers(), b'not json').status == 400
    foreign = app.handle("POST", "/api/rule", write_headers(origin="https://evil.example"), b'{"key": 1, "rule": "ignore"}')
    assert foreign.status == 403 and not db.conn.execute("SELECT 1 FROM item_rules WHERE key = 1").fetchall()


def test_a_busy_database_answers_503_for_a_rule(app, monkeypatch):
    def busy(*_args):
        """Fail like a locked database."""
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(app.db, "upsert_item_rule", busy)
    assert app.handle("POST", "/api/rule", write_headers(), b'{"key": 2, "rule": "keep"}').status == 503


def test_no_single_quoted_dashboard_string_holds_an_apostrophe():
    # A contraction inside a '...' JS string ends it early: the whole script fails and the page is blank.
    page = INDEX_HTML.read_text(encoding="utf-8")
    code = [line for line in page.splitlines() if not line.lstrip().startswith("//")]
    broken = [line.strip() for line in code if re.search(r"[(:,=]\s*'[^'\"`\n]*[A-Za-z]'[A-Za-z]", line)]
    assert broken == []


def test_every_table_row_is_its_own_tr():
    # rowHtml wraps a row in <tr> only for pages with selectKey; every other page's row must bring its own,
    # or the browser runs all the rows together into one line.
    live = INDEX_HTML.read_text(encoding="utf-8").split("const LIVE = {", 1)[1]
    specs = re.split(r"\n  (\w+): \{\n", live)[1:]
    for name, body in zip(specs[::2], specs[1::2]):
        row = re.search(r"row: r => `(.*?)`", body, re.S)
        if row and "selectKey" not in body:
            assert row.group(1).startswith("<tr") and "</tr>`" in body, name


def test_D65_week_cards_name_the_character_and_chain_rows_draw_their_lines():
    page = INDEX_HTML.read_text(encoding="utf-8")
    chip = page[page.index("const chip = r =>"):page.index("// Today's Needs a decision section")]
    assert "${esc(r.character)}" in chip and "chainLines(r," in chip and re.search(r"\.chip \.who[ {]", page)


def test_IU2_an_ahf_price_newer_than_the_intelligence_flags_every_page(app, db):
    from ahsync.intel.contract import MarketIntelligence
    publish(db, "week", M, {"rows": []})
    assert json.loads(app.handle("GET", f"/api/views/week?market={M}", GOOD).body)["prices_newer"] is False
    with db.transaction():
        db.stage_intel(MarketIntelligence(M, BUILT, BUILT, 1, {}))
        db.stage_view("week", M, {"rows": []}, BUILT)
    db.publish_refresh([M])
    db.upsert_current(M, "ahf", [(2589, 45, 20, BUILT - 3_600_000)])                   # older than the numbers
    assert json.loads(app.handle("GET", f"/api/views/week?market={M}", GOOD).body)["prices_newer"] is False
    db.upsert_current(M, "ahf", [(2589, 44, 20, BUILT + 3_600_000)])                   # an hourly file after the refresh
    reply = json.loads(app.handle("GET", f"/api/views/week?market={M}", GOOD).body)
    assert reply["prices_newer"] is True and reply["data"] == {"rows": []}        # numbers unchanged


def test_every_css_class_the_pages_build_bars_and_profession_rows_with_is_styled():
    page = INDEX_HTML.read_text(encoding="utf-8")
    for cls in ("bar", "prof", "tiles", "tile", "grid2", "card", "kv"):
        if f'class="{cls}"' in page:
            assert re.search(rf"\.{cls}[ {{,:]", page), f".{cls} is used but has no style"


def test_SEC9_a_reserve_is_stored_from_the_dashboard_and_checked_like_every_write(app, db, monkeypatch):
    from ahsync.web import server as server_module
    replans, exports = [], []
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [])
    monkeypatch.setattr(server_module, "export_plan", lambda *a: exports.append(a) or True)
    with db.transaction():
        db.conn.execute("INSERT INTO characters(id, market, gold) VALUES ('Amaya-Grommash', ?, 1)", (M,))
    reply = app.handle("POST", "/api/reserve", write_headers(), b'{"char": "Amaya-Grommash", "key": 2589, "qty": 5}')
    assert reply.status == 200 and json.loads(reply.body) == {"set": True}
    assert db.conn.execute("SELECT qty, source FROM reserves WHERE key = 2589").fetchall() == [(5, "dashboard")]
    assert len(replans) == 1 and len(exports) == 1
    assert app.handle("POST", "/api/reserve", write_headers(), b'{"char": "Amaya-Grommash", "key": 2589, "qty": -2}').status == 400
    assert app.handle("POST", "/api/reserve", write_headers(), b'{"char": "Nobody-X", "key": 2589, "qty": 1}').status == 400
    assert app.handle("POST", "/api/reserve", write_headers(), b'{"char": "Amaya-Grommash", "key": "x", "qty": 1}').status == 400
    foreign = app.handle("POST", "/api/reserve", write_headers(origin="https://evil.example"),
                         b'{"char": "Amaya-Grommash", "key": 4306, "qty": 1}')
    assert foreign.status == 403 and not db.conn.execute("SELECT 1 FROM reserves WHERE key = 4306").fetchall()


def test_a_busy_database_answers_503_for_a_reserve(app, db, monkeypatch):
    with db.transaction():
        db.conn.execute("INSERT INTO characters(id, market, gold) VALUES ('Amaya-Grommash', ?, 1)", (M,))

    def busy(*_args):
        """Fail like a locked database."""
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(app.db, "set_reserve", busy)
    assert app.handle("POST", "/api/reserve", write_headers(), b'{"char": "Amaya-Grommash", "key": 2, "qty": 1}').status == 503


def test_SEC10_the_item_search_only_reads_and_is_no_write_path(app, db):
    with db.transaction():
        db.conn.execute("INSERT INTO items(key, item_id, name, quality) VALUES (2589, 2589, 'Linen Cloth', 1)")
    before = db.conn.execute("SELECT COUNT(*) FROM item_rules").fetchone()
    reply = app.handle("GET", "/api/items?q=linen", GOOD)
    assert reply.status == 200 and json.loads(reply.body) == {"items": [{"key": "2589", "name": "Linen Cloth", "quality": 1}]}
    assert json.loads(app.handle("GET", "/api/items", GOOD).body) == {"items": []}
    assert app.handle("POST", "/api/items", write_headers(), b'{"q": "linen"}').status in (404, 405)
    assert db.conn.execute("SELECT COUNT(*) FROM item_rules").fetchone() == before


def test_a_busy_database_answers_503_for_an_item_search(app, monkeypatch):
    def busy(*_args, **_kwargs):
        """Fail like a locked database."""
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(app.db, "search_items", busy)
    assert app.handle("GET", "/api/items?q=linen", GOOD).status == 503


def test_D55_a_click_on_a_rows_control_does_not_select_the_row():
    page = INDEX_HTML.read_text(encoding="utf-8")
    handler = page[page.index("tr[data-select]').forEach"):][:400]
    assert "e.target.closest('select, button, input, a')" in handler and handler.index("closest") < handler.index("render(id)")


RISK_TOML = ('markets = ["forever.pvp.horde.us", "forever.pvp.alliance.us"]\n# my own note\n'
             'risk_tolerance = 0.30                         # share of the capital base (§3.4D.1)\n\n[realms]\n"R" = "pvp"\n')


def test_SEC11_the_risk_tolerance_rewrites_its_line_re_plans_and_is_checked_like_every_write(db, refreshes, tmp_path,
                                                                                             monkeypatch):
    from ahsync.web import server as server_module
    path = tmp_path / "config.toml"
    path.write_text(RISK_TOML, encoding="utf-8")
    replans, exports, told = [], [], []
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [M])
    monkeypatch.setattr(server_module, "export_plan", lambda *a: exports.append(a) or True)
    app = DashboardApp(db, Config(markets=(M, OTHER)), FakeClock(), refreshes, token="tok-123", port=8765,
                       config_path=path, config_changed=told.append)
    reply = app.handle("POST", "/api/risk_tolerance", write_headers(), b'{"risk_tolerance": 0.4}')
    assert reply.status == 200 and json.loads(reply.body) == {"set": True}
    assert path.read_text(encoding="utf-8") == RISK_TOML.replace("= 0.30 ", "= 0.40 ")      # only that line
    assert not (tmp_path / "config.toml.tmp").exists()
    assert app.config.risk_tolerance == 0.4 and told == [app.config]                  # the running app follows
    assert len(replans) == 1 and replans[0][2].risk_tolerance == 0.4 and len(exports) == 1   # re-planned, no history
    for bad in (b'{"risk_tolerance": 0.37}', b'{"risk_tolerance": "high"}', b'{"risk_tolerance": true}', b"[]", b"nope"):
        refused = app.handle("POST", "/api/risk_tolerance", write_headers(), bad)
        assert refused.status == 400 and "one of 0.1, 0.2, 0.3, 0.4 or 0.5" in json.loads(refused.body)["message"], bad
    foreign = app.handle("POST", "/api/risk_tolerance", write_headers(origin="https://evil.example"),
                         b'{"risk_tolerance": 0.1}')
    assert foreign.status == 403 and path.read_text(encoding="utf-8") == RISK_TOML.replace("= 0.30 ", "= 0.40 ")
    assert app.handle("GET", "/api/risk_tolerance", GOOD).status == 405                 # GET never changes state
    assert len(replans) == 1 and app.config.risk_tolerance == 0.4


def test_SEC11_a_config_that_cannot_be_written_keeps_the_setting_and_says_so_on_status(app, db, monkeypatch):
    from ahsync.web import server as server_module
    replans = []
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [])
    reply = app.handle("POST", "/api/risk_tolerance", write_headers(), b'{"risk_tolerance": 0.2}')   # no config.toml
    assert reply.status == 500 and json.loads(reply.body) == {"error": "config_not_written"}
    assert app.config.risk_tolerance == 0.3 and replans == []
    [line] = [s for s in db.statuses() if s.topic == "risk_tolerance"]
    assert (line.level, line.kind, line.data) == ("error", "risk_tolerance_not_saved", {"error": "OSError"})

    def busy(*_args, **_kwargs):
        """Fail like a locked database."""
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(app.db, "set_status", busy)
    assert app.handle("POST", "/api/risk_tolerance", write_headers(), b'{"risk_tolerance": 0.2}').status == 500


MIN_TOML = ('markets = ["forever.pvp.horde.us", "forever.pvp.alliance.us"]\n# my own note\n'
            'min_profit = 10000                            # copper (§3.4D.11)\nrisk_tolerance = 0.30\n\n[realms]\n"R" = "pvp"\n')


def test_SEC23_the_minimum_profit_rewrites_its_line_re_plans_and_is_checked_like_every_write(db, refreshes, tmp_path,
                                                                                            monkeypatch):
    from ahsync.web import server as server_module
    path = tmp_path / "config.toml"
    path.write_text(MIN_TOML, encoding="utf-8")
    replans, exports, told = [], [], []
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [M])
    monkeypatch.setattr(server_module, "export_plan", lambda *a: exports.append(a) or True)
    app = DashboardApp(db, Config(markets=(M, OTHER)), FakeClock(), refreshes, token="tok-123", port=8765,
                       config_path=path, config_changed=told.append)
    reply = app.handle("POST", "/api/min_profit", write_headers(), b'{"min_profit": 5000}')
    assert reply.status == 200 and json.loads(reply.body) == {"set": True}
    assert path.read_text(encoding="utf-8") == MIN_TOML.replace("= 10000 ", "= 5000 ")        # only that line
    assert not (tmp_path / "config.toml.tmp").exists()
    assert app.config.min_profit == 5000 and told == [app.config]                     # the running app follows
    assert len(replans) == 1 and replans[0][2].min_profit == 5000 and len(exports) == 1   # re-planned, no history
    for bad in (b'{"min_profit": 12345}', b'{"min_profit": "1g"}', b'{"min_profit": true}', b'{"min_profit": 5000.0}',
                b"[]", b"nope"):
        refused = app.handle("POST", "/api/min_profit", write_headers(), bad)
        assert refused.status == 400 and "one of 0, 1000, 5000" in json.loads(refused.body)["message"], bad
    foreign = app.handle("POST", "/api/min_profit", write_headers(origin="https://evil.example"), b'{"min_profit": 0}')
    assert foreign.status == 403 and path.read_text(encoding="utf-8") == MIN_TOML.replace("= 10000 ", "= 5000 ")
    assert app.handle("GET", "/api/min_profit", GOOD).status == 405                   # GET never changes state
    assert len(replans) == 1 and app.config.min_profit == 5000


def test_SEC23_a_config_that_cannot_be_written_keeps_the_minimum_and_says_so_on_status(app, db, monkeypatch):
    from ahsync.web import server as server_module
    replans = []
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [])
    reply = app.handle("POST", "/api/min_profit", write_headers(), b'{"min_profit": 0}')   # no config.toml
    assert reply.status == 500 and json.loads(reply.body) == {"error": "config_not_written"}
    assert app.config.min_profit == 10000 and replans == []
    [line] = [s for s in db.statuses() if s.topic == "min_profit"]
    assert (line.level, line.kind, line.data) == ("error", "min_profit_not_saved", {"error": "OSError"})


def test_portfolio_is_rendered_at_each_request_and_a_payload_from_the_previous_build_waits_for_a_refresh(app, db):
    staged = stage(DoNextInputs(mx.page_inputs(), {}))
    publish(db, "portfolio", M, staged)
    reply = app.handle("GET", f"/api/views/portfolio?market={M}", GOOD)
    assert reply.status == 200 and json.loads(reply.body)["data"] == json.loads(json.dumps(render(staged, app.clock.now_ms())))
    publish(db, "portfolio", M, {"tiles": [], "empty": None})          # the shape before Do next M6
    reply = app.handle("GET", f"/api/views/portfolio?market={M}", GOOD)
    assert reply.status == 404 and json.loads(reply.body) == {"error": "no_refresh_yet"}


def test_D109_the_portfolio_page_is_first_and_draws_the_strip_the_controls_and_one_do_next_table():
    page = INDEX_HTML.read_text(encoding="utf-8")
    assert page.index("['Portfolio', 'portfolio']") < page.index("['Today', 'today']")
    assert "saved : 'portfolio'" in page and "state = { page: 'portfolio'" in page
    body = page[page.index("const pfPage = "):page.index("const pfNotFundedRow = ")]
    order = [body.index(s) for s in ("pfStrip(d.strip)", "pfTiles(d.tiles)", "pfControls(d, values, details)",
                                     "pfDoNext(d, values, details)", "'Active positions'", "'How the pool was funded'")]
    assert order == sorted(order)
    assert "details ? pfTiles(d.tiles) : ''" in body                       # the capital tiles only under Details
    group = page[page.index("const pfGroup = "):page.index("const pfDoFoot = ")]
    assert "g.ids" in group and "g.more" in group and "rows[id]" in group  # the engine's order, cut and "more" line
    assert "'Adjusted'" not in page[page.index("const PF_COLS_POOL"):page.index("const pfPool = ")]   # D111


def test_D110_the_min_profit_dropdown_posts_its_own_value_and_reloads_and_the_risk_dropdown_still_posts():
    page = INDEX_HTML.read_text(encoding="utf-8")
    select = page[page.index("const pfMinProfitSelect"):page.index("const pfMinChanceSelect")]
    assert 'value="${esc(copper)}"' in select and "copper === mp.selected" in select
    setter = page[page.index("async function setMinProfit"):page.index("async function setMinProfit") + 500]
    assert "post('/api/min_profit', { min_profit: Number(sel.value) })" in setter and "load(id)" in setter
    assert "select[data-min-profit]').forEach(sel => { sel.onchange = () => setMinProfit(id, sel); }" in page
    risk = page[page.index("async function setRisk"):page.index("async function setRisk") + 600]
    assert "post('/api/risk_tolerance', { risk_tolerance: Number(sel.value) })" in risk and "load(id)" in risk


def test_D111_D112_details_is_kept_by_the_page_and_not_funded_is_a_sub_page_of_portfolio():
    page = INDEX_HTML.read_text(encoding="utf-8")
    assert "storage.get('ahsync.pfDetails') !== '0'" in page                   # on unless turned off
    assert "if (state.sub === 'not-funded') return pfNotFunded(d);" in page
    assert '<a href="#portfolio/not-funded">' in page and "subOfHash()" in page
    sub = page[page.index("const pfNotFunded = "):page.index("const pfNotFunded = ") + 900]
    assert "d.not_funded_groups" in sub and "g.title" in sub and "None." in sub


def test_every_portfolio_column_has_its_tooltip():
    page = INDEX_HTML.read_text(encoding="utf-8")
    block = page[page.index("const PF_COLS_A"):page.index("const STAGE_CLASSES")]
    headers = set(re.findall(r"\['([^']+)', [01]\]", block))
    assert headers and headers - set(COLUMN_HELP) == set()


def test_D76_the_page_bar_keeps_today_and_week_between_portfolio_and_on_the_ah():
    # The addon half (a Portfolio tab, no Today or Week) is MainWindow_spec's "the tab bar reads Portfolio, …".
    # Since M16 Gathering follows Flip (D80); since CD3 Cooldowns follows Gathering; since MV4 Sudden movers sits
    # between Flip and Gathering (SPEC §3.5).
    page = INDEX_HTML.read_text(encoding="utf-8")
    order = page[page.index("const ORDER = "):page.index("const nav = ")]
    assert re.findall(r"\['([^']+)', '(\w+)'\]", order) == [
        ("Portfolio", "portfolio"), ("Today", "today"), ("Week", "week"), ("On the AH", "on_ah"),
        ("Disenchant", "disenchant"), ("Craft", "craft"), ("Flip", "flip"), ("Sudden movers", "movers"),
        ("Gathering", "gathering"),
        ("Cooldowns", "cooldowns"), ("Inventory", "inventory"), ("History", "history"), ("Rules", "rules"), ("Characters", "characters"),
        ("Status", "status")]
    assert [p for _, p in re.findall(r"\['([^']+)', '(\w+)'\]", order)] == list(PAGES)


def test_SEC24_the_movers_page_is_a_get_that_changes_nothing_and_has_no_write(app, db):
    from ahsync.engine.movers_view import stage
    body = stage([], 19, BUILT, 26, BUILT)
    publish(db, "movers", M, body)
    before = list(db.conn.iterdump())
    foreign = app.handle("GET", f"/api/views/movers?market={M}", {"Host": "evil.example:8765"})
    assert foreign.status == 403 and b"movers" not in foreign.body
    reply = app.handle("GET", f"/api/views/movers?market={M}", GOOD)
    data = json.loads(reply.body)["data"]
    assert reply.status == 200 and data["carried"] and data["fresh"].endswith("movers through " + body["through"])
    assert list(db.conn.iterdump()) == before                                      # nothing stored, nothing changed
    refused = app.handle("POST", f"/api/views/movers?market={M}", write_headers(), b"{}")
    assert refused.status == 405 and list(db.conn.iterdump()) == before


def test_D80_the_gathering_page_follows_flip_is_served_and_carries_the_gold_pill(app, db):
    from ahsync.engine.gathering_view import gathering_view
    from ahsync.engine.views import GOLD_PAGES
    from tests.support import gathering_world as gw
    # Since MV4 Sudden movers sits between Flip and Gathering (SPEC §3.5).
    assert PAGES.index("gathering") == PAGES.index("movers") + 1 == PAGES.index("flip") + 2
    assert "gathering" in GOLD_PAGES
    body = {**gathering_view(gw.world()), "gold": "Gold 31g 40s · 2 characters · Mon 10:38"}
    publish(db, "gathering", M, body)
    reply = app.handle("GET", f"/api/views/gathering?market={M}", GOOD)
    data = json.loads(reply.body)["data"]
    assert reply.status == 200 and data["gold"] == "Gold 31g 40s · 2 characters · Mon 10:38"
    assert data == json.loads(json.dumps(body))                                   # served as stored
    page = INDEX_HTML.read_text(encoding="utf-8")
    gathering = page[page.index("  gathering: {"):page.index("  on_ah: {")]
    assert "render: (d, values, id) => gaPage(d, values, id)" in gathering and "bind: gaBind" in gathering


def gathering_js() -> str:
    """The Gathering page's drawing code in index.html."""
    page = INDEX_HTML.read_text(encoding="utf-8")
    return page[page.index("// ---------- Gathering (SPEC"):page.index("// ---------- live pages")]


def test_D81_the_gathering_page_under_all_characters():
    from ahsync.engine.gathering_view import gathering_view
    from tests.support import gathering_world as gw
    p = gathering_view(gw.world())
    assert p["header"] == "16 in the catalog · 7 with a rate · desktop only: the addon only records loot"
    js = gathering_js()
    cols = re.findall(r"\['([^']+)', [01], ", js[js.index("const GA_COLS"):js.index("const GA_CLASSES")])
    assert cols == ["Item", "Category", "Skill", "AH Price", "AH Qty", "Median 30d", "Deviation", "Items/hr",
                    "Character", "Net gold/hr", "Sell window", "Sell window price"]
    assert set(cols) <= set(p["help"])
    copper = next(r for r in gw.view_rows(p, "") if r["item"] == "Copper Ore")
    # M18: the historical cells (the mockup's "2s · +10% · … · Sat 17:00 · 2s 24c (+2% vs now)")
    assert [copper[k] for k in ("ah_price", "qty", "median", "deviation", "rate", "character", "net", "window",
                                "window_price", "window_delta")] == ["2s 20c", "64", "2s", "+10%", "38", "Brugan",
                                                                     "79s 25c", "Sat 17:00", "2s 24c", "+2% vs now"]
    sorted_by = dict(re.findall(r"\['([^']+)', [01], '([a-z_]+)'\]", js[js.index("const GA_COLS"):js.index("const GA_CLASSES")]))
    assert {sorted_by[c] for c in ("Median 30d", "Deviation", "Sell window", "Sell window price")} <= set(copper["sort"])
    assert copper["note"] == "Brugan: 3 sessions, 1 h 50 min" and p["selected"] == str(gw.COPPER)
    assert p["by_char"][""]["toggle"] == {"label": "Only what a character can gather", "disabled": True,
                                          "title": "Pick a character first"}
    assert p["by_char"][""]["foot"] == [
        ['16 materials · sorted by Net gold/hr, highest first, then AH Price; rows with "—" sort last', ""],
        ["4 no character can gather (amber Skill)", "amber"],
        ["Character = whose rate: the highest among the characters who can gather it", "muted"]]
    assert p["help"]["Character"].startswith("Whose observed or manual rate this is")
    assert p["help"]["Sell window"].startswith("The top selling window's start")
    assert COLUMN_HELP["Character"] == "Which of your characters does it"           # the other pages keep theirs
    assert COLUMN_HELP["Sell window"] == "When it is planned to sell: the day and the peak hour"
    assert "state.selected[id] || d.selected" in js and "class=\"selected\"" in js
    assert "view.toggle.disabled ? ' disabled' : ''" in js and "esc(view.toggle.title)" in js
    # Each row is sent once: a view picks the shared rows by its keys and lays its differing cells over them.
    assert "(view.keys || []).map(k => ({ ...shared[String(k)], ...((view.cells || {})[String(k)] || {}) }))" in js
    assert ".blocks.filter(b => !char || b.char === char)" in js and "lines: row.card_lines || []" in js


def test_D83_the_detail_draws_the_heatmap_marks_legend_reading_line_windows_and_seasonality():
    from ahsync.engine.gathering_view import gathering_view
    from tests.support import gathering_world as gw
    d = gathering_view(gw.world())["details"][str(gw.COPPER)]
    js = gathering_js()
    page = INDEX_HTML.read_text(encoding="utf-8")
    # the marks are the engine's: the page maps each to its outline class (the mockup's three outlines)
    assert "const GA_MARKS = { now: 'ga-now', top: 'ga-top', next: 'ga-next' };" in js and "GA_MARKS[mark]" in js
    assert {c[2] for r in d["heat"]["rows"] for c in r["cells"]} == {"", "now", "top", "next"}
    assert 'title="${esc(r.day)} ${esc(hours[h] || \'\')} ${esc(heat.texts[i])}"' in js and "d.heat_hours || []" in js


    assert ".heat .ga-now { outline: 2px solid var(--accent)" in page and "outline: 1px dashed #fffb" in page
    assert "outline: 1px dotted #fff5" in page
    assert "gaSwatch('ga-now', l.now), gaSwatch('ga-top', l.top), gaSwatch('ga-next', l.next)" in js
    # the reading line, the windows table and the timing lines are drawn as served, in E.7's order
    assert "(x.reading || []).map(([t, c])" in js and "['Rank', 1, null], ['Window', 0, null], ['Median price', 1, null]" in js
    history = js[js.index("function gaHistory"):js.index("function gaDetail")]
    assert history.index("gaHeat(x.heat, hours)") < history.index("x.windows.map") < history.index("gaLines(x.timing)")
    detail = js[js.index("function gaDetail"):js.index("function gaViewRows")]
    assert detail.index("gaLines(x.price)") < detail.index("gaRateCard(card, key)") < detail.index("marketCells(x.market)")
    assert detail.index("marketCells(x.market)") < detail.index("gaHistory(x, d.help || {}, d.heat_hours || [])")
    assert "if (x.history) return" in history                    # day one: the one line in place of the history


def test_D86_the_characters_page_tags_gathering_professions():
    page = INDEX_HTML.read_text(encoding="utf-8")
    characters = page[page.index("  characters: {"):page.index("  rules: {")]
    assert "${p.gathering ? ' <span class=\"muted\" style=\"font-size:12px\">· gathering</span>' : ''}" in characters
    assert "crafting and gathering alike" in characters


def gathering_characters(db: Database) -> None:

    """Amaya (Herbalism 45) and Brugan (Mining 68), as a professions read leaves them."""
    with db.transaction():
        db.conn.executemany("INSERT INTO characters(id, name, market, gold) VALUES (?, ?, ?, 0)",
                            [("Amaya-Grommash", "Amaya", M), ("Brugan-Grommash", "Brugan", M)])
        db.conn.executemany("INSERT INTO professions(char_id, profession, skill, max_skill) VALUES (?, ?, ?, 75)",
                            [("Amaya-Grommash", "Herbalism", 45), ("Brugan-Grommash", "Mining", 68)])


def test_SEC12_a_manual_rate_is_checked_stored_and_rebuilds_only_the_gathering_page(db, refreshes, monkeypatch,
                                                                                     caplog):
    from ahsync.web import server as server_module
    rebuilt, replans = [], []
    monkeypatch.setattr(server_module, "rebuild_gathering", lambda *a: rebuilt.append(a) or [M])
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [M])
    gathering_characters(db)
    clock = FakeClock()
    app = DashboardApp(db, Config(markets=(M,)), clock, refreshes, token="tok-123", port=8765)

    def post(payload, headers=None) -> Reply:
        """POST /api/manual_rate."""
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        reply = app.handle("POST", "/api/manual_rate", headers or write_headers(), body)
        return Reply(reply.status, dict(reply.headers), reply.body)

    ok = post({"char": "Amaya-Grommash", "key": 2449, "items_per_hour": 12})
    assert (ok.status, ok.json()) == (200, {"set": True})
    assert db.conn.execute("SELECT * FROM manual_rates").fetchall() == [("Amaya-Grommash", 2449, 12, clock.now_ms())]
    assert len(rebuilt) == 1 and replans == [] and refreshes.calls == []          # the page only, no re-plan
    for bad, reason in ((0, "whole number from 1 to 10,000"), (10001, "whole number from 1 to 10,000"),
                        (12.5, "whole number from 1 to 10,000"), ("fast", "whole number from 1 to 10,000"),
                        (True, "whole number from 1 to 10,000")):
        refused = post({"char": "Amaya-Grommash", "key": 2449, "items_per_hour": bad})
        assert refused.status == 400 and reason in refused.json()["message"], bad
    for payload, reason in (({"char": "Cara-Grommash", "key": 2449, "items_per_hour": 5}, "unknown character"),
                            ({"char": "Amaya-Grommash", "key": 99999, "items_per_hour": 5}, "not in the gathering catalog"),
                            ({"char": "Brugan-Grommash", "key": 2449, "items_per_hour": 5},
                             "Brugan can't gather Earthroot (no Herbalism)"),
                            ({"char": "Amaya-Grommash", "key": 2449}, "whole number"),
                            (b"[1]", "JSON object"), (b"nope", "JSON object")):
        refused = post(payload)
        assert (refused.status, refused.json()["error"]) == (400, "bad_request") and reason in refused.json()["message"]
    assert db.conn.execute("SELECT items_per_hour FROM manual_rates").fetchall() == [(12,)] and len(rebuilt) == 1
    cleared = post({"char": "Amaya-Grommash", "key": 2449, "items_per_hour": None})
    assert (cleared.status, cleared.json()) == (200, {"set": True}) and db.count("manual_rates") == 0
    assert post({"char": "Amaya-Grommash", "key": 2449, "clear": True}).json() == {"set": False}   # nothing to clear
    caplog.set_level(logging.WARNING, logger="ahsync.web")
    for headers in (write_headers(origin="https://evil.example"), write_headers(token=""),
                    write_headers(host="evil.example:8765")):
        refused = post({"char": "Amaya-Grommash", "key": 2449, "items_per_hour": 12}, headers)
        assert refused.status == 403
    assert db.count("manual_rates") == 0 and "tok-123" not in caplog.text
    assert app.handle("GET", "/api/manual_rate", GOOD).status == 405                 # GET never changes state

    def busy(*_args, **_kwargs):
        """Fail like a locked database."""
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(app.db, "set_manual_rate", busy)
    assert post({"char": "Amaya-Grommash", "key": 2449, "items_per_hour": 12}).status == 503


def test_D85_the_rate_card_posts_save_and_clear_and_reloads_the_rebuilt_payload():
    from ahsync.engine.gathering_view import gathering_view
    from tests.support import gathering_world as gw
    js = gathering_js()
    assert "post('/api/manual_rate', { char, key: Number(key), items_per_hour: value })" in js and "load(id)" in js
    assert "typed === null ? null" in js                                              # Clear posts null
    assert "button[data-ga-save]').forEach" in js and "button[data-ga-clear]').forEach" in js
    assert "gaRateCard(card, key)" in js and "b.override.placeholder" in js and "b.clear ?" in js
    assert "l.title ? ` title=" in js                                                # how a session ended, on hover
    # What the page redraws from: Brugan's 15 on Copper Ore, then cleared; Earthroot's active override.
    manual = gathering_view(gw.world(manual={**gw.MANUAL, (gw.BRUGAN, gw.COPPER): 15}))
    copper = next(r for r in gw.view_rows(manual, "") if r["item"] == "Copper Ore")
    assert (copper["rate"], copper["rate_sub"], copper["net"], copper["note"]) == ("15", "manual", "31s 28c",
                                                                                   "Brugan: manual rate")
    back = next(r for r in gw.view_rows(gathering_view(gw.world()), "") if r["item"] == "Copper Ore")
    assert (back["rate"], back["rate_sub"]) == ("38", "")
    earth = gw.view_card(gathering_view(gw.world()), "", gw.EARTHROOT)["blocks"][0]
    assert (earth["head"], earth["clear"], earth["override"]) == ("Amaya · 12/hr manual", True, None)


def test_D88_the_gathering_pages_empty_states_come_from_the_payload():
    js = gathering_js()
    assert "d.no_match.split('{q}').join(search)" in js and "d.no_match_filters" in js
    assert "gaOnly(values) && view.alert ?" in js and "esc(view.alert.title)" in js and "esc(view.alert.text)" in js
    assert "const last = d.no_rates ?" in js
    # The filters compare the engine's row fields only; categories OR, controls AND (GA10).
    assert "r.cats.some(c => values['cat_' + c] !== '0')" in js and "(!only || r.eligible)" in js


def test_D74_the_top_bar_draws_the_responses_gold_and_hides_the_pill_without_one(app, db):
    page = INDEX_HTML.read_text(encoding="utf-8")
    assert '<span class="pill gold" id="goldpill"' in page and "setGold(body.data && body.data.gold);" in page
    setter = page[page.index("function setGold"):page.index("function setGold") + 200]
    assert "pill.hidden = !text;" in setter and "pill.textContent = text || '';" in setter
    publish(db, "inventory", M, {"rows": [], "gold": "Gold 31g 40s · 2 characters · Mon 10:38"})
    reply = app.handle("GET", f"/api/views/inventory?market={M}", GOOD)
    assert json.loads(reply.body)["data"]["gold"] == "Gold 31g 40s · 2 characters · Mon 10:38"   # served as stored


def test_D75_D71_the_inventory_filter_picks_an_engine_view_and_the_disenchant_notice_comes_from_the_response():
    page = INDEX_HTML.read_text(encoding="utf-8")
    inventory = page[page.index("  inventory: {"):page.index("  status: {")]
    assert "pick: (d, values) => ({ ...d, ...((d.by_char || {})[values.character || ''] || {}) })" in inventory
    assert "{ id: 'character', label: 'Character', fromData: 'characters', test: () => true }" in inventory
    disenchant = page[page.index("  disenchant: {"):page.index("  craft: {")]
    assert "notice: d => d.notice ?" in disenchant and "esc(d.notice.title)" in disenchant
    assert "filterBar(id, rows) + (spec.notice ? spec.notice(data) : '') + body" in page


def test_the_top_bar_credit_follows_the_primary_source_and_the_page_only_draws_it(db, refreshes):
    from ahsync.intel.contract import MarketIntelligence
    with db.transaction():
        db.stage_intel(MarketIntelligence(M, BUILT, BUILT, 1, {}))
        db.stage_view("week", M, {"rows": []}, BUILT)
    db.publish_refresh([M])
    db.upsert_current(M, "ahledger", [(2589, 44, 20, BUILT + 3_600_000)])               # the table updated after the numbers

    def reply(sources: dict) -> dict:
        """The Today response of an app whose market has these sources."""
        config = Config(markets=(M,), sources=sources)
        app = DashboardApp(db, config, FakeClock(), refreshes, token="tok-123", port=8765)
        return json.loads(app.handle("GET", f"/api/views/week?market={M}", GOOD).body)

    default = reply({})                                                                 # the primary is AHledger
    assert default["prices_newer"] is True
    assert default["credit"] == {"text": "Prices from AHledger", "url": "https://ahledger.com"}
    ahf = reply({M: MarketSources(primary="ahf")})
    assert ahf["credit"] is None and ahf["prices_newer"] is False                       # no AHledger text with "ahf"
    page = INDEX_HTML.read_text(encoding="utf-8")
    draw = page[page.index("function setBuilt"):page.index("// ---------- table")]
    assert "credit.text" in draw and "credit.url" in draw and "Prices from" not in draw  # the text is the engine's


def test_S19_ahledger_is_credited_with_a_link_wherever_its_data_is_shown_and_never_called_your_scan(db, refreshes):
    from ahsync.engine import status_view
    from ahsync.engine.gathering import CatalogItem, Source
    from ahsync.engine.gathering_view import GatheringWorld, PriceFacts, gathering_view
    from ahsync.engine.status_view import MarketFacts, StatusFacts
    from ahsync.engine.views import source_label
    from ahsync.intel.contract import MarketIntelligence
    from tests.support import gathering_world as gw
    ahl, hour = "https://ahledger.com", 3_600_000
    now = BUILT + 30 * hour
    # the Status line carries the URL as its fourth field, and the coverage card's ahledger row links too
    market = MarketFacts(M, now // hour - 1, now, now, 5, None, None, 0, 0, primary="ahledger", ahledger_on=True,
                         ahledger_updated_ms=now - 26 * hour, ahledger_items=2207,
                         coverage_hours={"ahledger_h1": [now // hour - 3]}, coverage_sources=("local", "ahledger", "ahf"))
    view = status_view.status_view([], StatusFacts((market,), (), True, 1, 90), now, 0)
    [line] = [l for l in view["cards"][0]["lines"] if l[0] == "AHledger table"]
    assert line == ["AHledger table", "26 h old · 2,207 items", "amber", ahl]
    rows = {r["src"]: r for r in view["coverage"][0]["sources"]}
    assert (rows["ahledger"]["label"], rows["ahledger"]["url"], rows["ahf"]["url"], rows["local"]["url"]) == (
        "AHledger", ahl, None, None) and rows["ahledger"]["hours"] == 1                 # ahledger_h1 shows as ahledger
    # the item detail's "seen 26 h ago (AHledger)": label and URL are fields; the hourly bucket is AHledger too
    item = CatalogItem(1, "Odd Herb", ("Herbalism",), (Source("node", "Herbalism", 1),))
    for src in ("ahledger", "ahledger_h1"):
        page = gathering_view(GatheringWorld([item], {1: PriceFacts(50, gw.NOW - 26 * hour, src, 4, 3, med30=40, closes_30d=30)},
                                             {}, [], gw.NOW))
        row = gw.view_rows(page, "")[0]
        assert row["price_title"].startswith("seen 26 h ago (AHledger)") and (row["price_source"], row["price_url"]) == (
            "AHledger", ahl)
        assert page["fresh"][1] == ["prices from AHledger", "", ahl]               # the freshness line names its source
        assert "your scan" not in row["price_title"] and "your scan" not in page["fresh"][0][0]
        assert source_label(src) == "AHledger"
    ahf = gathering_view(GatheringWorld([item], {1: PriceFacts(50, gw.NOW - 26 * hour, "ahf", 4, 3, med30=40, closes_30d=30)},
                                        {}, [], gw.NOW))
    assert gw.view_rows(ahf, "")[0]["price_url"] is None and all(len(s) == 2 for s in ahf["fresh"])
    # the top bar: "Prices from AHledger", linked, with the default primary; nothing with "ahf"
    with db.transaction():
        db.stage_intel(MarketIntelligence(M, BUILT, BUILT, 1, {}))
        db.stage_view("week", M, {"rows": []}, BUILT)
    db.publish_refresh([M])

    def credit(sources: dict):
        """The top bar credit the Today response carries under these market sources."""
        app = DashboardApp(db, Config(markets=(M,), sources=sources), FakeClock(), refreshes, token="tok-123", port=8765)
        return json.loads(app.handle("GET", f"/api/views/week?market={M}", GOOD).body)["credit"]
    assert credit({}) == {"text": "Prices from AHledger", "url": ahl}
    assert credit({M: MarketSources(primary="ahf")}) is None


def test_D97_get_api_app_serves_the_shell_s_payload_and_is_unknown_without_a_shell(db, refreshes):
    config = Config(markets=(M,))
    plain = DashboardApp(db, config, FakeClock(), refreshes, token="tok-123", port=8765)
    assert plain.handle("GET", "/api/app", {"Host": "localhost:8765"}).status == 404
    shell = DashboardApp(db, config, FakeClock(), refreshes, token="tok-123", port=8765,
                         app_hooks=AppHooks(lambda _db, _config: {"version": "0.3.1", "setup": False},
                                            lambda e: ("set", e)))
    reply = shell.handle("GET", "/api/app", {"Host": "localhost:8765"})
    assert reply.status == 200 and json.loads(reply.body) == {"version": "0.3.1", "setup": False}
    assert shell.handle("POST", "/api/app", {"Host": "localhost:8765"}).status == 405


def test_SEC14_post_api_autostart_is_checked_like_every_write_and_maps_the_shell_s_outcome(db, refreshes, caplog):
    entry: list[bool] = []

    def set_autostart(enabled: bool) -> tuple[str, bool]:
        entry[:] = [enabled] if enabled else []
        return "set", enabled

    app = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765,
                       app_hooks=AppHooks(lambda _db, _config: {}, set_autostart))
    headers = write_headers(origin="http://localhost:8765", host="localhost:8765")

    def post(body: bytes, h: dict = headers) -> tuple[int, dict]:
        reply = app.handle("POST", "/api/autostart", h, body)
        return reply.status, json.loads(reply.body)

    assert post(b'{"enabled": true}') == (200, {"set": True, "enabled": True}) and entry == [True]
    assert post(b'{"enabled": false}') == (200, {"set": True, "enabled": False}) and entry == []
    with caplog.at_level(logging.WARNING, logger="ahsync.web"):
        refused = post(b'{"enabled": true}', {**headers, "Origin": "http://evil.example"})
    assert refused[0] == 403 and entry == [] and "tok-123" not in caplog.text
    assert post(b'{"enabled": "yes"}') == (400, {"error": "bad_request", "message": "enabled must be true or false"})
    assert post(b"not json") == (400, {"error": "bad_request", "message": "enabled must be true or false"})
    assert app.handle("GET", "/api/autostart", {"Host": "localhost:8765"}).status == 405


def test_DR11_FM51_the_shell_s_refusal_and_failure_answer_400_and_500(db, refreshes):
    outcomes = iter([("bad_location", False), ("not_set", False)])
    app = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765,
                       app_hooks=AppHooks(lambda _db, _config: {}, lambda _enabled: next(outcomes)))
    bad = app.handle("POST", "/api/autostart", write_headers(), b'{"enabled": true}')
    assert (bad.status, json.loads(bad.body)) == (400, {"error": "bad_location",
                                                        "message": "Move AHSync to Applications, then turn it on again"})
    failed = app.handle("POST", "/api/autostart", write_headers(), b'{"enabled": true}')
    assert (failed.status, json.loads(failed.body)) == (500, {"error": "autostart_not_set"})


def test_post_api_autostart_is_unknown_without_the_app_shell(app):
    assert app.handle("POST", "/api/autostart", write_headers(), b'{"enabled": true}').status == 404


def test_FM57_a_port_another_server_listens_on_is_refused_and_ours_is_never_shared(db, refreshes):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    other = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)     # SO_REUSEADDR, like an older AHSync
    try:
        port = other.server_address[1]
        app = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=port)
        with pytest.raises(OSError):
            start_dashboard(app, port)
    finally:
        other.server_close()
    ours = start_dashboard(app, port)
    try:
        with pytest.raises(OSError):
            ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    finally:
        stop_dashboard(ours)
    stop_dashboard(start_dashboard(app, port))          # bound again at once (setup's hand-over)



def test_FM59_binding_the_dashboard_looks_up_no_name(db, refreshes, monkeypatch):
    import socket

    def no_lookup(*_args):
        raise AssertionError("getfqdn: a reverse-DNS query macOS treats as local-network access")

    monkeypatch.setattr(socket, "getfqdn", no_lookup)
    app = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=0)
    server = start_dashboard(app, 0)
    try:
        assert (server.server_name, server.server_port) == ("127.0.0.1", app.port)
    finally:
        stop_dashboard(server)

def test_SEC15_restart_to_update_stops_only_with_a_verified_update_and_a_good_write(db, refreshes, tmp_path, caplog):
    from ahsync.app.installer import waiting_install
    from ahsync.app.update_check import write_meta

    stops: list[bool] = []
    setup = tmp_path / "updates" / "AHSync-0.4.0-windows-x64-setup.exe"

    def restart_hook(db_: Database, config: Config) -> bool:
        """The shell's answer: stop only when a verified, newer update waits that may install itself."""
        if waiting_install(db_, "0.3.1", config, setup.parent, lambda v: f"AHSync-{v}-windows-x64-setup.exe") is None:
            return False
        stops.append(True)
        return True

    app = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765,
                       config_path=tmp_path / "config.toml",
                       app_hooks=AppHooks(lambda _db, _config: {}, lambda e: ("set", e), restart=restart_hook))
    restart = "/api/update/restart"
    assert app.handle("POST", restart, write_headers(), b"{}").status == 409             # nothing downloaded
    setup.parent.mkdir()
    setup.write_bytes(b"installer")
    write_meta(db, {"tag": "v0.4.0", "checked_ms": 5, "downloaded": "0.4.0", "downloaded_path": str(setup)})
    with caplog.at_level(logging.WARNING, logger="ahsync.web"):
        assert app.handle("POST", restart, write_headers(origin="http://evil.example"), b"{}").status == 403
        assert app.handle("POST", restart, write_headers(token=""), b"{}").status == 403
        assert app.handle("GET", restart, GOOD).status == 405
    assert stops == [] and "tok-123" not in caplog.text                                  # nothing stopped
    reply = app.handle("POST", restart, write_headers(), b"{}")
    assert (reply.status, json.loads(reply.body), stops) == (200, {"restarting": True}, [True])
    blocked = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765,
                           config_path=tmp_path / "config.toml",
                           app_hooks=AppHooks(lambda _db, _config: {}, lambda e: ("set", e),
                                              restart=lambda _db, _config: "bridge_in_use"))
    reply = blocked.handle("POST", restart, write_headers(), b"{}")                       # FM88: the click says why
    assert (reply.status, json.loads(reply.body)) == (409, {"error": "bridge_in_use",
                                                            "message": "Quit Claude Desktop (it runs the AI assistant bridge), then press Restart to update."})
    write_meta(db, {"cant_replace": "1"})                                                # FM54: it can't install itself
    assert app.handle("POST", restart, write_headers(), b"{}").status == 409
    no_shell = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765)
    assert no_shell.handle("POST", restart, write_headers(), b"{}").status == 404        # python -m ahsync


def test_the_update_toggles_rewrite_one_line_each_and_are_checked_like_every_write(db, refreshes, tmp_path,
                                                                                         caplog):
    from ahsync.app.update_check import read_meta, write_meta
    from ahsync.config import load_config

    config_path = tmp_path / "config.toml"
    config_path.write_text('# mine\nmarkets = ["forever.pvp.horde.us"]\nupdate_channel = "beta"\n', encoding="utf-8")
    told: list = []
    app = DashboardApp(db, Config(markets=(M,), update_channel="beta"), FakeClock(), refreshes, token="tok-123",
                       port=8765, config_path=config_path, config_changed=told.append,
                       app_hooks=AppHooks(lambda _db, _config: {}, lambda e: ("set", e)))
    write_meta(db, {"checked_ms": 5, "etag": '"e1"'})

    def post(path: str, body: bytes, headers: dict | None = None) -> tuple[int, dict]:
        reply = app.handle("POST", path, headers or write_headers(), body)
        return reply.status, json.loads(reply.body)

    assert post("/api/update/auto", b'{"enabled": false}') == (200, {"set": True, "enabled": False})
    assert post("/api/update/channel", b'{"channel": "stable"}') == (200, {"set": True, "channel": "stable"})
    assert config_path.read_text(encoding="utf-8") == ('# mine\nmarkets = ["forever.pvp.horde.us"]\n'
                                                       'update_channel = "stable"\nauto_update = false\n')
    loaded = load_config(config_path, {}, tmp_path)
    assert (loaded.auto_update, loaded.update_channel) == (False, "stable") and told[-1].update_channel == "stable"
    meta = read_meta(db)
    assert meta.get("left_beta") == "1" and "checked_ms" not in meta and "etag" not in meta   # DR26; asked again
    before = config_path.read_bytes()
    with caplog.at_level(logging.WARNING, logger="ahsync.web"):
        for path, body in (("/api/update/auto", b'{"enabled": true}'), ("/api/update/channel", b'{"channel": "beta"}')):
            assert post(path, body, write_headers(origin="http://evil.example"))[0] == 403
            assert post(path, body, write_headers(token=""))[0] == 403
            assert app.handle("GET", path, GOOD).status == 405
    assert config_path.read_bytes() == before and "tok-123" not in caplog.text
    assert post("/api/update/auto", b'{"enabled": "no"}') == (400, {"error": "bad_request",
                                                                    "message": "enabled must be true or false"})
    assert post("/api/update/channel", b'{"channel": "nightly"}') == (400, {"error": "bad_request",
                                                                            "message": "channel must be stable or beta"})
    assert post("/api/update/channel", b'["beta"]')[0] == 400
    assert app.handle("POST", "/api/update/restart", write_headers(), b"{}").status == 409   # nothing waits (SEC15)
    assert post("/api/update/channel", b'{"channel": "beta"}') == (200, {"set": True, "channel": "beta"})
    assert "left_beta" not in read_meta(db)


def test_an_update_toggle_whose_config_cannot_be_written_is_500_and_without_the_shell_404(db, refreshes, app):
    shell = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765,
                         app_hooks=AppHooks(lambda _db, _config: {}, lambda e: ("set", e)))
    reply = shell.handle("POST", "/api/update/auto", write_headers(), b'{"enabled": false}')
    assert (reply.status, json.loads(reply.body)) == (500, {"error": "config_not_written"})
    assert shell.config.auto_update is True                                     # unchanged
    assert app.handle("POST", "/api/update/auto", write_headers(), b'{"enabled": false}').status == 404
    assert app.handle("POST", "/api/update/channel", write_headers(), b'{"channel": "beta"}').status == 404


def test_D98_the_status_payload_carries_the_app_card_only_with_the_shell(db, refreshes, app):
    payload = {"version": "0.3.1", "version_text": "0.3.1 · built 2 Nov", "channel": "stable", "auto_update": True,
               "wow_path": "C:/wow", "data_folder": "%LOCALAPPDATA%\\AHSync",
               "update": {"text": "up to date · checked 06:00", "url": None, "pill": None, "restart": False,
                          "class": ""},
               "autostart": {"enabled": True, "available": True, "note": ""},
               "addon": {"text": "AHProfit installed · up to date", "class": ""}}
    seen: list = []
    shell = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765,
                         app_hooks=AppHooks(lambda d, c: seen.append((d, c)) or payload, lambda e: ("set", e)))
    card = json.loads(shell.handle("GET", "/api/views/status", GOOD).body)["data"]["app_card"]
    assert card["title"] == "AHSync app" and card["pill"] == "0.3.1 · built 2 Nov" and seen[0] == (db, shell.config)
    assert json.loads(app.handle("GET", "/api/views/status", GOOD).body)["data"]["app_card"] is None


def test_the_tray_reads_the_update_state_without_waiting_on_a_busy_dashboard(db, refreshes):
    from ahsync.app.update_check import write_meta

    shell = DashboardApp(db, Config(markets=(M,)), FakeClock(), refreshes, token="tok-123", port=8765)
    write_meta(db, {"tag": "v0.4.0"})
    state, synced = shell.tray_facts()
    assert state.tag == "v0.4.0" and synced is None
    with shell._lock:
        assert shell.tray_facts() is None


def test_D100_a_cloud_markets_view_carries_the_engines_freshness_pill(db):
    from ahsync.config import CloudConfig
    from ahsync.intel.contract import MarketIntelligence
    sat = 20_036 * 86_400_000                                       # a Saturday
    config = Config(markets=(M,), cloud=CloudConfig("https://x.cloudfront.net"),
                    sources={M: MarketSources("blizzard", ("blizzard",), {})})
    app = DashboardApp(db, config, FakeClock(sat + 15 * 3_600_000 + 20 * 60_000), Refreshes(), token="tok-123", port=8765)
    publish(db, "craft", M, {"rows": [], "hidden": 0})
    assert json.loads(app.handle("GET", f"/api/views/craft?market={M}", GOOD).body)["freshness"] is None   # no summary yet
    with db.transaction():                                          # the re-plan stages the views with the document
        db.stage_view("craft", M, {"rows": [], "hidden": 0}, BUILT)
        db.stage_intel(MarketIntelligence(M, sat + 9 * 3_600_000, sat + 15 * 3_600_000 + 2 * 60_000, 4, {}))
    db.publish_refresh([M], with_intel=[M])
    body = json.loads(app.handle("GET", f"/api/views/craft?market={M}", GOOD).body)
    assert body["freshness"] == {"text": "prices 18 min old · baselines Sat 09:00", "stale": False}


def test_D107_item_names_are_plain_text_in_their_quality_colour():
    from ahsync.engine.gathering_view import GATHERING_HELP
    page = INDEX_HTML.read_text(encoding="utf-8")
    item = re.search(r"const item = \(name, quality\) => (.*);\n", page).group(1)
    assert item == "`<span class=\"${qualityClass(quality)}\">${esc(name)}</span>`"
    assert "auctionhouse.fyi" not in page                                # no name links there any more
    assert COLUMN_HELP["Item"] == GATHERING_HELP["Item"] == "The item, in its quality colour"


def test_D108_a_pages_main_table_scrolls_in_a_box_that_ends_above_the_windows_bottom():
    page = INDEX_HTML.read_text(encoding="utf-8")
    assert ".scrollx.fit { overflow: auto; } .scrollx.fit thead th { position: sticky; top: 0; z-index: 1; }" in page
    assert "td.num .sub { white-space: nowrap; }" in page                 # "volume unknown" on one line
    assert "const FIT_MIN_PX = 300, FIT_GAP_PX = 16;" in page
    assert "Math.max(FIT_MIN_PX, window.innerHeight - top - FIT_GAP_PX)" in page
    assert "window.addEventListener('resize', () => fitTables(document));" in page
    render = page[page.index("function render(id)"):page.index("// The page's controls")]
    assert render.count("fitTables(card);") == 2                           # both the table and the spec.render paths
    assert "<div class=\"scrollx fit\"><table><thead><tr>${head}</tr></thead><tbody>${shown" in render
    gathering = page[page.index("function gaPage"):page.index("// Gathering's own controls")]
    assert "<div class=\"scrollx fit\"><table>" in gathering
    cooldowns = page[page.index("function cdPage"):page.index("function cdBind")]
    assert "<div class=\"scrollx fit\"><table>" in cooldowns                  # SPEC §3.4F.6, CD3
    assert page.count("scrollx fit") == 3                                  # only the main tables; small ones keep .scrollx


def test_CD20_the_cooldowns_page_is_rendered_at_each_request_with_the_servers_clock(app, db):
    from ahsync.engine.cooldowns_view import render
    from tests.support import cooldowns_world as cw
    now = app.clock.now_ms()
    tessa = cw.with_(cw.TESSA, ready={17187: (now + 26 * cw.HOUR, now - 22 * cw.HOUR)})
    staged = cw.base(holders=[cw.AMAYA, tessa])
    publish(db, "cooldowns", M, staged)
    first = json.loads(app.handle("GET", "/api/views/cooldowns", GOOD).body)["data"]
    assert first == render(staged, now)
    tessa_line = lambda data: next(r for r in data["rows"] if r["spell"] == 17187)["who"]["lines"][1]["text"]
    assert tessa_line(first) == "Tessa 1 d 2 h"
    app.clock.advance(cw.HOUR)
    assert tessa_line(json.loads(app.handle("GET", "/api/views/cooldowns", GOOD).body)["data"]) == "Tessa 1 d 1 h"


# ---------------------------------------------------------------- D114: the real page in a headless browser

def headless_world(tmp_path, kind: str):
    """A dashboard on a real socket over one of two worlds: the refresh world (real action ids, so Skip can post) or
    D109's staged payload (DN9's twelve rows). Yields (app, its database, now)."""
    from ahsync.app import refresh
    from tests.ahsync.app import test_refresh as rw
    from tests.support import do_next_world as w
    path = tmp_path / f"{kind}.db"
    db = Database.open(path, FakeClock().now_ms(), None)
    if kind == "refresh":
        rw.seed(db)
        refresh.refresh_all(db, rw.NOW, rw.CFG)
        market, now = rw.M, rw.NOW
    else:
        market, now = M, w.NOW
        from ahsync.engine.movers_view import stage as movers_stage
        with db.transaction():                     # a refresh stages every page; the bar fetches movers (MV4)
            db.stage_view("portfolio", market, w.dashboard_payload(), now)
            db.stage_view("movers", market, movers_stage([], 19, now, 26, now), now)
        db.publish_refresh([market])
    db.close()
    server_db = open_server_db(path)
    app = DashboardApp(server_db, Config(markets=(market,)), FakeClock(now), Refreshes(), token=new_token(), port=0)
    return app, server_db, start_dashboard(app, 0)


def page_text(browser, url: str, ready: str) -> str:
    """Load a dashboard page and return its visible text once `ready` holds."""
    browser.goto(url)
    browser.wait_for(ready)
    return browser.evaluate("document.getElementById('card').innerText")


@pytest.mark.parametrize("kind", ["refresh", "d109"])
def test_D114_portfolio_today_and_not_funded_render_in_a_browser_without_errors(tmp_path, kind):
    from tests.support.headless import Browser, find_browser
    executable = find_browser()
    if executable is None:
        pytest.skip("no Chromium browser installed (set AHSYNC_BROWSER)")
    app, server_db, server = headless_world(tmp_path, kind)
    base = f"http://127.0.0.1:{app.port}/"
    try:
        with Browser(executable) as browser:
            loaded = "state.data.{0} && document.querySelector('#card .pf .card')"
            texts = {"details on": page_text(browser, base + "#portfolio", loaded.format("portfolio"))}
            browser.evaluate("localStorage.setItem('ahsync.pfDetails', '0')")
            texts["details off"] = page_text(browser, base + "#portfolio", loaded.format("portfolio"))
            texts["not funded"] = page_text(browser, base + "#portfolio/not-funded", loaded.format("portfolio"))
            browser.evaluate("localStorage.setItem('ahsync.pfDetails', '1')")
            texts["today"] = page_text(browser, base + "#today", loaded.format("today"))
            assert "How the pool was funded" in texts["details on"] and "How the pool was funded" not in texts["details off"]
            assert "Do next" in texts["details off"] and "Now" in texts["today"] and "Tied up" not in texts["today"]
            assert "Would fund with more room" in texts["not funded"]
            for name, text in texts.items():
                assert not re.search(r"\bundefined\b|\bNaN\b", text), name
            if kind == "d109":
                assert "10 actions you can do now" in texts["today"] and "Mageweave Cloth" in texts["today"]
            else:                                   # Skip still posts from the Today page (D114, SEC1)
                action = browser.evaluate("document.querySelector('#card [data-skip]').dataset.skip")
                browser.evaluate("document.querySelector('#card [data-skip]').click()")
                browser.wait_for("document.getElementById('notice').textContent.startsWith('Skipped')")
                status = server_db.conn.execute("SELECT status FROM actions WHERE action_id = ?", (action,)).fetchone()
                assert status == ("skipped",)
            assert browser.errors == []
            # outside the app shell /api/app is 404 by design (SPEC §3.7), and the page has no favicon
            assert all(n.endswith(("/api/app", "/favicon.ico")) for n in browser.network), browser.network
    finally:
        stop_dashboard(server)
        server_db.close()


def test_SEC25_forgetting_a_character_is_checked_like_every_write_and_deletes_only_on_a_good_request(app, db, monkeypatch):
    from ahsync.state.forgotten import FORGOTTEN_PREFIX
    from ahsync.web import server as server_module
    replans, exports = [], []
    monkeypatch.setattr(server_module, "replan_all", lambda *a: replans.append(a) or [])
    monkeypatch.setattr(server_module, "export_plan", lambda *a: exports.append(a) or True)
    with db.transaction():
        db.conn.execute("INSERT INTO characters(id, market, gold) VALUES ('Whoorc-', ?, 1), ('Missus-', ?, 1)", (M, M))
        db.conn.execute("INSERT INTO inventory VALUES ('Whoorc-', 'bags', 13423, 131, 0)")
    body = b'{"char": "Whoorc-"}'
    for headers in (write_headers(origin="https://evil.example"), write_headers(token="")):
        assert app.handle("POST", "/api/forget_character", headers, body).status == 403
    for bad in (b'{"char": "Nobody-"}', b'{"char": 7}', b'["Whoorc-"]', b"not json"):
        reply = app.handle("POST", "/api/forget_character", write_headers(), bad)
        assert (reply.status, json.loads(reply.body)) == (400, {"error": "bad_request"}), bad
    assert app.handle("GET", "/api/forget_character", {"Host": "127.0.0.1:8765"}, b"").status == 405
    assert db.count("inventory") == 1 and replans == [] and db.get_meta(FORGOTTEN_PREFIX + "Whoorc-") is None
    reply = app.handle("POST", "/api/forget_character", write_headers(), body)
    assert (reply.status, json.loads(reply.body)) == (200, {"set": True})
    assert db.count("inventory") == 0 and [r[0] for r in db.conn.execute("SELECT id FROM characters")] == ["Missus-"]
    assert db.get_meta(FORGOTTEN_PREFIX + "Whoorc-") is not None
    assert len(replans) == 1 and len(exports) == 1                                  # re-planned, plan file rewritten


def test_D120_each_character_card_has_a_forget_button_that_confirms_before_it_posts():
    page = INDEX_HTML.read_text(encoding="utf-8")
    cards = page[page.index("  characters: {"):page.index("  rules: {")]
    assert 'data-forget-char="${esc(c.char_id)}"' in cards and 'data-forget-text="${esc(c.forget)}"' in cards
    assert ">Forget…</button>" in cards
    handler = page[page.index("async function forgetCharacter"):page.index("async function setRule")]
    assert handler.index("window.confirm(btn.dataset.forgetText)) return;") < handler.index("post('/api/forget_character'")
    assert "{ char: btn.dataset.forgetChar }" in handler and "load(id)" in handler
    assert "button[data-forget-char]').forEach(btn => { btn.onclick = () => forgetCharacter(id, btn); }" in page
