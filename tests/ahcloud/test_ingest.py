"""Tests for ahcloud/ingest.py: raw snapshots into the history, its one writer (SPEC §2.4 Ingest; BZ10-BZ16,
BZ56-BZ58, BZ61, FM72-FM76, FM83, FM85)."""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from ahcloud import ingest
from ahcloud.daily import run_daily
from ahcloud.ingest import (COMPACT_DAYS, DB_KEY, EMPTY, LAST_INGESTED, REBUILD_REPLAY_MS, REBUILDING, REFUSED, STATE_KEY,
                            compact_prefix, emit_outcome, key_time_ms, read_state, run_ingest)
from ahcloud.publish import read_latest
from ahcloud.store import LocalStore, PreconditionFailed
from ahsync.collect.blizzard import raw_envelope, raw_key
from ahsync.collect.observations import bootstrap_window
from ahsync.db.sqlite import Database, DatabaseError
from ahsync.engine.volume import SALES_PAIR_MAX_GAP_MS
from ahsync.engine.lifetimes import LIFETIME_LOOKBACK_MS
from tests.support.cloud_world import (A_MS, B, B_MS, C_MS, HOUR, LINEN, M, SNAP_A, SNAP_B, SNAP_C, SPAULDERS,
                                       FakeCatalog, house, linen)
from tests.support.fake_clock import FakeClock

DAY_MS = 86_400_000
NOW = C_MS + 10 * 60_000                       # the runs' clock: only the state file reads it


def stores(tmp_path, *snaps):
    """A data store with raw snapshots, and an empty intel store."""
    data, intel = LocalStore(tmp_path / "data"), LocalStore(tmp_path / "intel")
    for at_ms, envelope in snaps:
        data.put(raw_key(M, at_ms), envelope)
    return data, intel


def ingest_run(data, tmp_path, catalog=None, **kwargs):
    """One Ingest run with a fake catalog and clock."""
    return run_ingest(data, catalog or FakeCatalog(), M, tmp_path / "ingest", FakeClock(NOW), **kwargs)


def cycle(data, intel, tmp_path, catalog=None, **kwargs):
    """An Ingest run, then the daily analysis: what the old single daily run did. Returns the Ingest outcome."""
    outcome = ingest_run(data, tmp_path, catalog, **kwargs)
    run_daily(data, intel, M, tmp_path / "run")
    return outcome


def history(data, tmp_path) -> Database:
    """The uploaded history database, opened from a copy."""
    path = tmp_path / "check.db"
    path.write_bytes(data.get(DB_KEY).data)
    return Database.open(path, 0, None)


def shifted(envelope: bytes, at_ms: int) -> bytes:
    """The same snapshot under another Last-Modified."""
    body = json.loads(gzip.decompress(envelope))
    body["last_modified"] = format_datetime(datetime.fromtimestamp(at_ms / 1000, timezone.utc), usegmt=True)
    return gzip.compress(json.dumps(body).encode(), mtime=0)


def hourly_snaps(first_ms: int, count: int) -> list[tuple[int, bytes]]:
    """`count` snapshots an hour apart from first_ms, alternating B's and C's books."""
    return [(first_ms + i * HOUR, shifted(SNAP_B if i % 2 == 0 else SNAP_C, first_ms + i * HOUR)) for i in range(count)]


def test_BZ10_ingest_then_the_analysis_publish_every_new_snapshot_as_the_baselines(tmp_path):
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    catalog = FakeCatalog()
    outcome = cycle(data, intel, tmp_path, catalog)
    assert (outcome.state, outcome.ingested, outcome.last_ingested_at_ms) == ("ingested", 2, B_MS)
    doc, pointer = read_latest(intel, M)
    assert (doc.built_ms, doc.observations_until_ms, pointer.built_ms) == (B_MS, B_MS, B_MS)
    linen_intel = doc.items[LINEN]
    assert (linen_intel.cur, linen_intel.cur_qty, linen_intel.book) == (125, 10, ((125, 10, 4, 1),))
    assert doc.catalog[LINEN] == ("Linen Cloth", 1, 7, 13, None, "forever") and doc.catalog[SPAULDERS][2] == 4
    assert doc.coverage == ((A_MS // HOUR, B_MS // HOUR),) and doc.settings["default_sell_prob"] == 0.25
    assert linen_intel.recent_sold.split(",")[-1] == "4" and linen_intel.last_hour == (4.0, 0.0, 0.0)
    db = history(data, tmp_path)
    try:
        assert db.get_meta(LAST_INGESTED) == str(B_MS)
        scans = {r[0] for r in db.conn.execute("SELECT scan_id FROM scans")}
        assert scans == {f"blizzard:{M}:{A_MS}", f"blizzard:{M}:{B_MS}"}
        sold = db.conn.execute("SELECT sold FROM volume_d1 WHERE key = ? AND src = 'blizzard'", (LINEN,)).fetchone()
        assert sold == (4.0,)                                                    # the id diff, A to B
    finally:
        db.close()
    assert sorted(k.rsplit("/", 1)[1] for k in data.list(compact_prefix(M))) == [
        f"{A_MS}.json.gz", f"{B_MS}.json.gz", "index.json"]
    assert catalog.ranges == [(LINEN, LINEN + 999), (SPAULDERS, SPAULDERS + 999)]


def test_BZ56_an_ingest_run_writes_the_history_then_its_state_and_publishes_nothing(tmp_path):
    data, intel = stores(tmp_path, (A_MS, SNAP_A))
    ingest_run(data, tmp_path)
    for at_ms, envelope in ((B_MS, SNAP_B), (C_MS, SNAP_C)):
        data.put(raw_key(M, at_ms), envelope)
    order = []
    original, original_file = data.put, data.put_file
    data.put = lambda key, value, if_match=None: (order.append(key), original(key, value, if_match))[1]
    data.put_file = lambda key, path, if_match=None: (order.append(key), original_file(key, path, if_match))[1]
    outcome = ingest_run(data, tmp_path)
    assert (outcome.state, outcome.ingested, outcome.pending, outcome.lag_ms) == ("ingested", 2, 0, 0)
    assert order[-3:] == [DB_KEY, compact_prefix(M) + "index.json", STATE_KEY]  # the index and state after the history
    assert all(k.startswith(compact_prefix(M)) and k.endswith("000.json.gz") for k in order[:-3])   # the new files first
    state = read_state(data)
    assert (state["last_ingested_at_ms"], state["newest_seen_ms"], state["pending"]) == (C_MS, C_MS, 0)
    assert (state["outcome"], state["ingested"], state["refused"], state["finished_ms"]) == ("ingested", 2, 0, NOW)
    assert read_latest(intel, M) is None                                          # the analysis publishes, not Ingest


def test_BZ57_a_backlog_drains_twelve_snapshots_a_run_and_ends_where_one_run_would(tmp_path):
    snaps = hourly_snaps(A_MS, 31)
    data, intel = stores(tmp_path / "capped", snaps[0])
    ingest_run(data, tmp_path / "capped")                                        # a history exists
    for at_ms, envelope in snaps[1:]:
        data.put(raw_key(M, at_ms), envelope)                                     # then 30 pending
    runs = [ingest_run(data, tmp_path / "capped") for _ in range(3)]
    assert [(r.ingested, r.pending) for r in runs] == [(12, 18), (12, 6), (6, 0)]
    assert runs[0].lag_ms == (30 - 12) * HOUR and runs[2].lag_ms == 0
    assert read_state(data)["newest_seen_ms"] == snaps[-1][0]
    run_daily(data, intel, M, tmp_path / "capped" / "run")
    whole_data, whole_intel = stores(tmp_path / "whole", *snaps)
    cycle(whole_data, whole_intel, tmp_path / "whole", cap=None)
    assert read_latest(intel, M)[1].sha256 == read_latest(whole_intel, M)[1].sha256      # SM8: byte for byte


def test_BZ58_a_run_with_nothing_new_reads_only_the_state_and_the_listing(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    ingest_run(data, tmp_path)
    reads = []
    original = data.get
    data.get = lambda key: (reads.append(key), original(key))[1]
    outcome = ingest_run(data, tmp_path)
    assert (outcome.state, outcome.ingested, outcome.last_ingested_at_ms) == ("up_to_date", 0, B_MS)
    assert reads == [STATE_KEY]                                                    # neither the history nor the compact files
    assert read_state(data)["outcome"] == "up_to_date"


def test_BZ58_a_lost_state_file_costs_one_full_run_and_nothing_else(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    ingest_run(data, tmp_path)
    data.put(STATE_KEY, b"{not json")
    before = data.get(DB_KEY).etag
    assert ingest_run(data, tmp_path).state == "up_to_date"
    assert data.get(DB_KEY).etag == before and read_state(data)["newest_seen_ms"] == B_MS


def test_BZ11_a_second_cycle_with_nothing_new_republishes_the_same_baselines(tmp_path):
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    cycle(data, intel, tmp_path)
    first = read_latest(intel, M)
    catalog = FakeCatalog()
    assert cycle(data, intel, tmp_path, catalog).state == "up_to_date" and catalog.ranges == []
    assert read_latest(intel, M)[1].sha256 == first[1].sha256                 # same snapshots, same bytes


def test_FM83_a_run_that_lost_the_race_fails_without_overwriting_or_moving_its_state(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    ingest_run(data, tmp_path)
    state = read_state(data)
    data.put(raw_key(M, B_MS), SNAP_B)
    original = data.put_file

    def another_writer_first(key, path, if_match=None):
        if key == DB_KEY:
            data.put(DB_KEY, b"a local rebuild's database")
        return original(key, path, if_match)

    data.put_file = another_writer_first
    index = data.get(compact_prefix(M) + "index.json").data
    with pytest.raises(PreconditionFailed):
        ingest_run(data, tmp_path)
    assert data.get(DB_KEY).data == b"a local rebuild's database"            # never overwritten blind
    assert read_state(data) == state                                           # the state file not written
    assert data.get(compact_prefix(M) + "index.json").data == index           # nor the compact index


def test_FM83_a_lost_runs_compact_index_never_misleads_the_next_run(tmp_path):
    snaps = hourly_snaps(A_MS, 4)
    whole_data, whole_intel = stores(tmp_path / "whole", *snaps)
    cycle(whole_data, whole_intel, tmp_path / "whole", cap=None)
    data, intel = stores(tmp_path / "raced", *snaps[:2])
    ingest_run(data, tmp_path / "raced")
    for at_ms, envelope in snaps[2:]:
        data.put(raw_key(M, at_ms), envelope)
    data.put(compact_prefix(M) + "index.json", b"[]")                       # a lost run's index, missing everything
    cycle(data, intel, tmp_path / "raced")
    assert read_latest(intel, M)[1].sha256 == read_latest(whole_intel, M)[1].sha256      # built from the files


def test_FM83_the_command_line_says_another_writer_won(tmp_path, monkeypatch, capsys):
    from ahcloud import __main__ as cli

    def lost(*args, **kwargs):
        raise PreconditionFailed(DB_KEY)

    monkeypatch.setattr(cli, "run_ingest", lost)
    env = {"BLIZZARD_CLIENT_ID": "a", "BLIZZARD_CLIENT_SECRET": "b"}
    assert cli.main(["ingest", "--store", str(tmp_path)], env=env, home=tmp_path) == 1
    assert "another writer uploaded the history meanwhile; run it again" in capsys.readouterr().err


def test_BZ13_a_late_snapshot_is_ingested_in_time_order(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A), (C_MS, SNAP_C))
    ingest_run(data, tmp_path)
    data.put(raw_key(M, B_MS), SNAP_B)                                       # B arrives after C was ingested
    data.put(STATE_KEY, b"{}")                                               # (a real collector never writes out of order)
    assert ingest_run(data, tmp_path).ingested == 1
    db = history(data, tmp_path)
    try:
        assert db.conn.execute("SELECT COUNT(*) FROM scans").fetchone() == (3,)
    finally:
        db.close()


def test_BZ14_books_go_after_two_days_and_history_after_ninety_and_the_raw_stays(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    ingest_run(data, tmp_path)
    later = A_MS + 3 * DAY_MS
    data.put(raw_key(M, later), shifted(SNAP_B, later))
    ingest_run(data, tmp_path)
    db = history(data, tmp_path)
    try:
        assert {r[0] for r in db.conn.execute("SELECT scan_id FROM scans")} == {f"blizzard:{M}:{later}"}
    finally:
        db.close()
    assert len(data.list(f"raw/{M}/")) == 3                                  # raw is kept forever


def test_BZ16_what_forever_lacks_comes_from_classic_era_marked_as_such(tmp_path):
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    full = FakeCatalog().records
    catalog = FakeCatalog({LINEN: full[LINEN]}, fallback={SPAULDERS: full[SPAULDERS]})
    cycle(data, intel, tmp_path, catalog)
    doc = read_latest(intel, M)[0]
    assert doc.catalog[LINEN][5] == "forever" and doc.catalog[SPAULDERS] == ("Fortified Spaulders", 2, 4, 412, None, "classic1x")
    assert catalog.fallback_ranges == [(SPAULDERS, SPAULDERS + 999)]         # only what Forever lacked


def test_BZ16_an_item_the_search_does_not_know_is_asked_again_after_a_week(tmp_path):
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    catalog = FakeCatalog({LINEN: FakeCatalog().records[LINEN]})             # Spaulders unknown to both searches
    cycle(data, intel, tmp_path, catalog)
    doc = read_latest(intel, M)[0]
    assert LINEN in doc.catalog and SPAULDERS not in doc.catalog and SPAULDERS in doc.items
    again = FakeCatalog()
    data.put(raw_key(M, C_MS), SNAP_C)
    ingest_run(data, tmp_path, again)
    assert again.ranges == []                                                # not asked again within the week


def test_FM74_a_refused_snapshot_is_set_aside_and_the_rest_is_ingested(tmp_path, caplog):
    bad = house(B, [], [{**linen(2455, 10), "time_left": "EXPIRED"}])
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (B_MS, bad), (C_MS, SNAP_C))
    outcome = cycle(data, intel, tmp_path)
    assert (outcome.state, outcome.ingested, outcome.refused, outcome.last_ingested_at_ms) == ("ingested", 2, 1, C_MS)
    assert read_latest(intel, M)[0].built_ms == C_MS and read_state(data)["refused"] == 1
    assert raw_key(M, B_MS) in caplog.text and "unknown time_left" in caplog.text
    db = history(data, tmp_path)
    try:
        assert db.get_meta(REFUSED) == f"[{B_MS}]"
        assert {r[0] for r in db.conn.execute("SELECT scan_id FROM scans")} == {f"blizzard:{M}:{A_MS}", f"blizzard:{M}:{C_MS}"}
    finally:
        db.close()
    data.put(STATE_KEY, b"{}")                                               # force the full path: B is still set aside
    again = ingest_run(data, tmp_path)
    assert (again.state, again.ingested, again.refused) == ("up_to_date", 0, 0)


def test_FM74_a_first_batch_refused_whole_is_kept_so_the_next_run_moves_on(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "REBUILD_SNAPSHOTS_PER_RUN", 2)                  # a history from nothing (BZ63)
    bad = [(A_MS + i * HOUR, house(B, [], [{**linen(2455, 10), "time_left": "EXPIRED"}])) for i in range(2)]
    bad = [(at, shifted(envelope, at)) for at, envelope in bad]
    data, _ = stores(tmp_path, *bad, (A_MS + 2 * HOUR, shifted(SNAP_B, A_MS + 2 * HOUR)))
    first = ingest_run(data, tmp_path, cap=2)
    assert (first.state, first.refused, first.pending) == ("empty", 2, 1)
    second = ingest_run(data, tmp_path, cap=2)
    assert (second.state, second.ingested, second.pending) == ("ingested", 1, 0)


def test_BZ23_the_daily_document_carries_each_items_ended_shares(tmp_path):
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B))
    cycle(data, intel, tmp_path)
    doc = read_latest(intel, M)[0]
    assert doc.items[SPAULDERS].expired_share == 1.0                                               # short, gone: expired
    assert doc.items[LINEN].expired_share is None                                                  # nothing ended
    db = history(data, tmp_path)
    try:
        assert db.conn.execute("SELECT ended, expired FROM lifetimes_d1 WHERE key = ?", (SPAULDERS,)).fetchall() == [(1.0, 1.0)]
    finally:
        db.close()


def test_FM72_a_damaged_database_fails_the_ingest_run(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    data.put(DB_KEY, b"this is not a database" * 200)
    with pytest.raises(DatabaseError):
        ingest_run(data, tmp_path)
    assert data.get(STATE_KEY) is None


def test_FM85_a_run_that_dies_mid_batch_leaves_the_history_and_the_next_run_redoes_it(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    ingest_run(data, tmp_path)
    before, state = data.get(DB_KEY).etag, read_state(data)
    data.put(raw_key(M, B_MS), SNAP_B)
    data.put(raw_key(M, C_MS), SNAP_C)

    class Timeout(Exception):
        """Lambda stops the run."""

    real = ingest.snapshot
    calls = []

    def dying(store, key, market):
        calls.append(key)
        if len(calls) == 2:
            raise Timeout()
        return real(store, key, market)

    ingest.snapshot = dying
    try:
        with pytest.raises(Timeout):
            ingest_run(data, tmp_path)
    finally:
        ingest.snapshot = real
    assert data.get(DB_KEY).etag == before and read_state(data) == state       # nothing uploaded, nothing moved
    assert ingest_run(data, tmp_path).ingested == 2                              # the same snapshots, next run


def test_raw_keys_carry_their_snapshot_time():
    assert key_time_ms(raw_key(M, B_MS)) == B_MS - B_MS % 1000


class RacingStore(LocalStore):
    """A data store where another writer uploads the database the first time the rebuild lists the raw."""

    raced = False

    def list(self, prefix: str, start_after: str = "") -> list[str]:
        if prefix.startswith("raw/") and not self.raced:
            self.raced = True
            self.put(DB_KEY, b"the scheduled run's database")
        return super().list(prefix, start_after)


def test_FM76_a_rebuild_replays_only_the_retention_window_and_never_overwrites_blind(tmp_path):
    old_ms = A_MS - 100 * DAY_MS
    data, _ = stores(tmp_path, (old_ms, shifted(SNAP_A, old_ms)), (A_MS, SNAP_A), (B_MS, SNAP_B))
    ingest_run(data, tmp_path)
    outcome = ingest_run(data, tmp_path, fresh=True)
    assert (outcome.state, outcome.ingested) == ("ingested", 2)                 # the 100-day-old snapshot is left out
    assert REBUILD_REPLAY_MS == 90 * DAY_MS + DAY_MS + 66 * HOUR   # the lookback grew from 36 h with BZ44's rate window
    racing = RacingStore(tmp_path / "data")
    with pytest.raises(PreconditionFailed):
        ingest_run(racing, tmp_path, fresh=True)
    assert racing.get(DB_KEY).data == b"the scheduled run's database"           # kept, not overwritten
    assert ingest_run(racing, tmp_path, fresh=True).state == "ingested"


def test_FM72_a_rebuild_from_raw_gives_the_byte_identical_document(tmp_path):
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (B_MS, SNAP_B), (C_MS, SNAP_C))
    cycle(data, intel, tmp_path)
    incremental = read_latest(intel, M)[1]
    data.put(DB_KEY, b"this is not a database" * 200)                       # the state is damaged
    outcome = cycle(data, intel, tmp_path, fresh=True)
    assert (outcome.state, outcome.ingested, outcome.rebuilding_until_ms) == ("ingested", 3, None)
    assert read_latest(intel, M)[1].sha256 == incremental.sha256              # raw is the source of truth


def test_BZ61_a_rebuild_runs_over_several_runs_and_the_analysis_waits_for_it(tmp_path, monkeypatch):
    snaps = hourly_snaps(A_MS, 9)
    data, intel = stores(tmp_path, *snaps)
    cycle(data, intel, tmp_path, cap=None)
    incremental = read_latest(intel, M)[1]
    monkeypatch.setattr(ingest, "REBUILD_SNAPSHOTS_PER_RUN", 4)
    first = ingest_run(data, tmp_path, fresh=True)
    newest = snaps[-1][0]
    assert (first.ingested, first.pending, first.rebuilding_until_ms) == (4, 5, newest)
    assert run_daily(data, intel, M, tmp_path / "run").state == "rebuilding"     # nothing published meanwhile
    assert read_latest(intel, M)[1] == incremental
    second = ingest_run(data, tmp_path)                                          # a scheduled run, at the rebuild cap
    assert (second.ingested, second.pending, second.rebuilding_until_ms) == (4, 1, newest)
    third = ingest_run(data, tmp_path)
    assert (third.ingested, third.pending, third.rebuilding_until_ms) == (1, 0, None)
    db = history(data, tmp_path)
    try:
        assert db.get_meta(REBUILDING) is None
    finally:
        db.close()
    assert run_daily(data, intel, M, tmp_path / "run").state == "published"
    assert read_latest(intel, M)[1].sha256 == incremental.sha256              # the incremental history's document


def empty_house(at_ms: int) -> bytes:
    """An empty house (BZ5): the auctions body has no `auctions` key."""
    stamp = format_datetime(datetime.fromtimestamp(at_ms / 1000, timezone.utc), usegmt=True)
    return raw_envelope(2, 113, stamp, 0, json.dumps({"id": 113, "name": "Empty"}).encode(),
                        json.dumps({"id": 113, "auctions": []}).encode())


def test_BZ62_empty_houses_in_a_backlog_never_stall_ingest(tmp_path):
    empties = [(A_MS + i * HOUR, empty_house(A_MS + i * HOUR)) for i in range(1, 14)]
    last_ms = A_MS + 14 * HOUR
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    ingest_run(data, tmp_path)                                                   # a history holding A
    for at_ms, envelope in [*empties, (last_ms, shifted(SNAP_B, last_ms))]:
        data.put(raw_key(M, at_ms), envelope)
    first = ingest_run(data, tmp_path)
    assert (first.state, first.ingested, first.pending) == ("ingested", 0, 2)          # 12 empty
    second = ingest_run(data, tmp_path)
    assert (second.ingested, second.pending, second.last_ingested_at_ms) == (1, 0, last_ms)   # 1 empty, then B
    db = history(data, tmp_path)
    try:
        assert json.loads(db.get_meta(EMPTY)) == [at for at, _ in empties]
    finally:
        db.close()
    data.put(STATE_KEY, b"{}")                                               # the full path: nothing pending again
    assert ingest_run(data, tmp_path).state == "up_to_date"


def test_BZ63_a_history_from_nothing_is_marked_rebuilding_until_it_catches_up(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "REBUILD_SNAPSHOTS_PER_RUN", 2)
    snaps = hourly_snaps(A_MS, 3)
    data, intel = stores(tmp_path, *snaps)                                   # raw, and no history.db
    first = ingest_run(data, tmp_path)
    assert (first.ingested, first.pending, first.rebuilding_until_ms) == (2, 1, snaps[-1][0])
    assert run_daily(data, intel, M, tmp_path / "run").state == "rebuilding"
    assert ingest_run(data, tmp_path).rebuilding_until_ms is None
    assert run_daily(data, intel, M, tmp_path / "run").state == "published"


def test_BZ61_a_rebuild_whose_newest_snapshot_is_refused_still_finishes(tmp_path):
    bad_ms = B_MS
    data, intel = stores(tmp_path, (A_MS, SNAP_A), (bad_ms, house(B, [], [{**linen(2455, 10), "time_left": "EXPIRED"}])))
    outcome = ingest_run(data, tmp_path, cap=None, fresh=True)
    assert (outcome.ingested, outcome.refused, outcome.rebuilding_until_ms) == (1, 1, None)
    db = history(data, tmp_path)
    try:
        assert db.get_meta(REBUILDING) is None                                    # so the analysis may publish
    finally:
        db.close()


def test_the_handler_reports_its_outcome_and_the_historys_lag(tmp_path, monkeypatch):
    data = LocalStore(tmp_path / "data")
    snaps = hourly_snaps(A_MS, 15)
    data.put(raw_key(M, snaps[0][0]), snaps[0][1])
    ingest_run(data, tmp_path)                                                   # a history exists
    for at_ms, envelope in snaps[1:]:
        data.put(raw_key(M, at_ms), envelope)
    for name, value in {"DATA_BUCKET": "data", "MARKET": M, "SECRET_NAME": "wowauction/blizzard-api"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(ingest.aws, "S3Store", lambda bucket: data)
    monkeypatch.setattr(ingest, "from_secret", lambda name, get: SimpleNamespace(client_id="a", secret="b"))
    monkeypatch.setattr(ingest, "BlizzardClient", lambda *args: FakeCatalog())
    monkeypatch.setattr(ingest, "WORKDIR", tmp_path / "lambda-tmp")
    metrics = []
    monkeypatch.setattr(ingest.aws, "metric", lambda name, value, dims, now: metrics.append((name, value)))
    result = ingest.handler({}, None)
    assert (result["mode"], result["state"], result["ingested"], result["pending"]) == ("scheduled", "ingested", 12, 2)
    names = [name for name, _ in metrics]
    assert names == ["ingest_ingested", "history_lag_minutes", "history_file_mb", "history_live_mb",
                     "ingest_free_disk_mb", "history_items"]
    assert metrics[:2] == [("ingest_ingested", 1), ("history_lag_minutes", 120)]
    assert ingest.handler({"mode": "rebuild"}, None)["mode"] == "rebuild"


def test_the_compact_store_keeps_every_snapshot_a_replay_reads():
    # the state's rebuild writes the ledger from the start of the day before the newest snapshot's (up to 48 h back)
    # and replays 66 h before that; a late snapshot (a day old at most) replays 66 h before itself
    assert COMPACT_DAYS * DAY_MS >= max(2 * DAY_MS + LIFETIME_LOOKBACK_MS, DAY_MS + LIFETIME_LOOKBACK_MS)


def downloads(monkeypatch) -> list[int]:
    """Record where each run's compact download starts (the downloads still happen)."""
    asked: list[int] = []
    real = ingest.download_compact
    monkeypatch.setattr(ingest, "download_compact", lambda data, root, market, first, last: (
        asked.append(first), real(data, root, market, first, last)))
    return asked


def without_state(data) -> None:
    """The uploaded history as the batch pass left it: no carried state (the cutover, BZ67)."""
    path = data.root / DB_KEY
    db = Database.open(path, 0, None)
    with db.transaction():
        db.clear_life_state(M, "blizzard")
    db.close()


def test_BZ56_a_scheduled_run_downloads_the_database_and_the_new_raw_only(tmp_path, monkeypatch):
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    ingest_run(data, tmp_path)
    asked = downloads(monkeypatch)
    data.put(raw_key(M, B_MS), SNAP_B)
    assert ingest_run(data, tmp_path).ingested == 1 and asked == []            # D2: no compact file read


def test_BZ67_the_cutover_downloads_from_the_newest_book_not_an_empty_house(tmp_path, monkeypatch, caplog):
    empty_ms = A_MS + DAY_MS                                     # the newest raw is an empty house, a day after A
    b_ms = empty_ms + HOUR
    data, _ = stores(tmp_path, (A_MS, SNAP_A), (empty_ms, empty_house(empty_ms)))
    ingest_run(data, tmp_path)                                   # the history: A's book, and the empty one remembered
    without_state(data)
    data.put(raw_key(M, b_ms), shifted(SNAP_B, b_ms))
    asked = downloads(monkeypatch)
    caplog.set_level("INFO", logger="ahcloud.ingest")
    ingest_run(data, tmp_path)
    assert asked == [bootstrap_window(A_MS)[0]]                  # from A, the state's newest, not the empty house
    assert any("replay: downloading the compact snapshots" in r.getMessage() for r in caplog.records)
    asked.clear()
    data.put(raw_key(M, b_ms + HOUR), shifted(SNAP_C, b_ms + HOUR))
    ingest_run(data, tmp_path)
    assert asked == []                                            # the state is carried from then on


def test_BZ66_a_late_snapshot_downloads_from_66_hours_before_it(tmp_path, monkeypatch):
    data, _ = stores(tmp_path, (A_MS, SNAP_A), (C_MS, SNAP_C))
    ingest_run(data, tmp_path)
    data.put(raw_key(M, B_MS), SNAP_B)                           # older than C, stored after it
    data.put(STATE_KEY, b"{}")                                   # (past the early exit, as BZ13)
    asked = downloads(monkeypatch)
    ingest_run(data, tmp_path)
    assert asked == [B_MS - LIFETIME_LOOKBACK_MS]


def test_BZ64_each_ingest_run_profiles_its_stages_in_one_log_line(tmp_path):
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    ingest_run(data, tmp_path)
    data.put(raw_key(M, B_MS), SNAP_B)
    data.put(raw_key(M, C_MS), SNAP_C)
    full = json.loads(ingest_run(data, tmp_path).profile)
    assert (full["profile"], full["outcome"], full["snapshots"], full["pending"]) == ("ingest", "ingested", 2, 0)
    assert set(full["stages_ms"]) == {"state", "download", "ingest", "recompute", "catalog", "prune", "upload"}
    assert all(isinstance(ms, int) and ms >= 0 for ms in full["stages_ms"].values())
    assert sum(full["stages_ms"].values()) <= full["total_ms"]
    marks = [full["rss_mb"][s] for s in ("state", "download", "ingest", "recompute", "catalog", "prune", "upload")
             if s in full["rss_mb"]]
    assert marks == sorted(marks)                                                # a high-water mark never falls
    early = json.loads(ingest_run(data, tmp_path).profile)
    assert (early["outcome"], set(early["stages_ms"])) == ("up_to_date", {"state"})
    text = json.dumps(full) + json.dumps(early)
    assert M not in text and "raw/" not in text and "state/" not in text      # no key, market or bucket
    assert "profile" not in data.get(STATE_KEY).data.decode()                  # not in the state file


def test_BZ79_a_run_that_uploads_reports_the_historys_size_its_free_disk_and_its_items(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "MB", 1)                                          # bytes, so a tiny history shows
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    outcome = ingest_run(data, tmp_path)
    size = outcome.size
    assert size.file_mb == len(data.get(DB_KEY).data)                             # the file as uploaded
    assert 0 < size.live_mb <= size.file_mb and size.free_disk_mb > 0
    assert size.items == 2                                                        # Linen and the Spaulders
    line = json.loads(outcome.profile)
    assert (line["file_mb"], line["live_mb"]) == (size.file_mb, size.live_mb)
    metrics = []
    monkeypatch.setattr(ingest.aws, "metric", lambda name, value, dims, now: metrics.append((name, value, dims)))
    emit_outcome(M, outcome, NOW)
    assert ("history_file_mb", size.file_mb, {"market": M}) in metrics
    assert ("history_items", 2, {"market": M}) in metrics
    quiet = ingest_run(data, tmp_path)                                           # nothing new: nothing uploaded
    assert quiet.state == "up_to_date" and quiet.size is None and "file_mb" not in json.loads(quiet.profile)
    metrics.clear()
    emit_outcome(M, quiet, NOW)
    assert [name for name, _, _ in metrics] == ["ingest_up_to_date", "history_lag_minutes"]


def test_FM91_ingest_uploads_its_working_file_checkpointed_and_never_a_second_copy(tmp_path):
    import sqlite3

    from ahcloud.ingest import checkpointed
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    ingest_run(data, tmp_path)
    data.put(raw_key(M, B_MS), SNAP_B)
    assert ingest_run(data, tmp_path).ingested == 1
    files = sorted(p.name for p in (tmp_path / "ingest").iterdir() if p.is_file())
    assert "upload.db" not in files and [f for f in files if f.endswith(".db")] == ["history.db"]
    assert read_state(data)["last_ingested_at_ms"] == B_MS and history(data, tmp_path).get_meta(LAST_INGESTED) == str(B_MS)
    db = Database.open(tmp_path / "held.db", 0, None)
    with db.transaction():
        db.set_meta("x", "1")
    reader = sqlite3.connect(tmp_path / "held.db")
    reader.execute("BEGIN")
    reader.execute("SELECT * FROM meta").fetchall()                           # a read held open blocks a TRUNCATE
    with pytest.raises(RuntimeError, match="held back"):
        checkpointed(db)
    reader.close()
    db.conn.execute("BEGIN")
    with pytest.raises(RuntimeError, match="transaction open"):
        checkpointed(db)
    db.conn.execute("ROLLBACK")
    assert checkpointed(db) == db.path
    db.close()


def loose_history(path) -> Database:
    """A history with about 2 MB of rows deleted, so most of its file is free pages."""
    db = Database.open(path, 0, None)
    with db.transaction():
        for i in range(400):
            db.set_meta(f"filler{i}", "x" * 5_000)
        db.set_meta("kept", "1")
    with db.transaction():
        for i in range(400):
            db.conn.execute("DELETE FROM meta WHERE name = ?", (f"filler{i}",))
    ingest.checkpointed(db)
    return db


def test_BZ81_a_history_a_quarter_free_is_uploaded_compacted_and_a_tight_one_as_it_is(tmp_path, monkeypatch):
    import sqlite3

    db = loose_history(tmp_path / "history.db")
    monkeypatch.setattr(ingest, "COMPACT_FREE_MIN_BYTES", 1_000_000)
    upload = ingest.upload_file(db, tmp_path)
    assert upload != db.path and upload.stat().st_size < db.path.stat().st_size / 2
    copy = sqlite3.connect(upload)
    assert copy.execute("PRAGMA freelist_count").fetchone()[0] == 0
    assert copy.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    assert copy.execute("SELECT name, value FROM meta").fetchall() == db.conn.execute("SELECT name, value FROM meta").fetchall()
    copy.close()
    upload.unlink()
    monkeypatch.setattr(ingest, "COMPACT_FREE_MIN_BYTES", 100_000_000)          # under the bytes bound
    assert ingest.upload_file(db, tmp_path) == db.path
    monkeypatch.setattr(ingest, "COMPACT_FREE_MIN_BYTES", 0)
    monkeypatch.setattr(ingest, "COMPACT_FREE_SHARE", 1.0)                       # under the share bound
    assert ingest.upload_file(db, tmp_path) == db.path
    db.close()


def test_BZ81_a_run_uploads_the_compacted_copy_reports_its_size_and_deletes_it(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "MB", 1)
    monkeypatch.setattr(ingest, "COMPACT_FREE_MIN_BYTES", 0)
    monkeypatch.setattr(ingest, "COMPACT_FREE_SHARE", 0.0)                       # every run compacts
    data, _ = stores(tmp_path, (A_MS, SNAP_A))
    outcome = ingest_run(data, tmp_path)
    uploaded = data.get(DB_KEY).data
    assert outcome.size.file_mb == len(uploaded)
    assert history(data, tmp_path).conn.execute("PRAGMA freelist_count").fetchone()[0] == 0
    assert [p.name for p in (tmp_path / "ingest").iterdir() if p.name.endswith(".db")] == ["history.db"]


def test_FM101_without_room_or_when_the_copy_fails_the_working_file_is_uploaded(tmp_path, monkeypatch, caplog):
    db = loose_history(tmp_path / "history.db")
    monkeypatch.setattr(ingest, "COMPACT_FREE_MIN_BYTES", 1_000_000)
    monkeypatch.setattr(ingest.shutil, "disk_usage", lambda path: SimpleNamespace(free=1_000, total=1, used=1))
    with caplog.at_level("WARNING", logger="ahcloud.ingest"):
        assert ingest.upload_file(db, tmp_path) == db.path
    assert "not compacted" in caplog.text and "free disk" in caplog.text
    monkeypatch.undo()
    monkeypatch.setattr(ingest, "COMPACT_FREE_MIN_BYTES", 1_000_000)
    (tmp_path / ingest.COMPACT_NAME).mkdir()                                     # the copy's path is taken
    caplog.clear()
    with caplog.at_level("WARNING", logger="ahcloud.ingest"):
        assert ingest.upload_file(db, tmp_path) == db.path
    assert "not compacted" in caplog.text
    db.close()
