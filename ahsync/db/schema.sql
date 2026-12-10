-- AHSync database, schema version 1 (SPEC §3.2). Applied by store/db.py on start.
-- Money: integer copper. Time: UTC Unix ms unless the column says hour/day.
-- Every statement is idempotent (IF NOT EXISTS), so re-applying is harmless.

CREATE TABLE IF NOT EXISTS meta(
    name  TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS items(
    key INTEGER PRIMARY KEY, item_id INTEGER NOT NULL, name TEXT, quality INTEGER, ilvl INTEGER,
    class INTEGER, subclass INTEGER, vendor_buy INTEGER, vendor_sell INTEGER, stack INTEGER, updated INTEGER,
    vendor_src TEXT                -- 'game': vendor_sell came from the addon's itemNames (A92, BZ25); else NULL
);

-- Hourly candles, one row per item, UTC day (floor(t / 86400000)) and source, the day's hours packed in `data`
-- (history/hourly_codec; schema 38, S33-S36): open, high, low, close in copper and units per hour, each NULL or a
-- whole number. Prices may be NULL (nothing listed), never 0 for "none". Read by hand through the TEMP view
-- `candles_h1` (history/hourly_sql). No (market, day) index: a per-market time query steps through the keys (S26).
CREATE TABLE IF NOT EXISTS candles_h1d(
    market TEXT NOT NULL, key INTEGER NOT NULL, day INTEGER NOT NULL, src TEXT NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY(market, key, day, src)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS candles_d1(
    market TEXT NOT NULL, key INTEGER NOT NULL, t INTEGER NOT NULL,
    open INTEGER, high INTEGER, low INTEGER, close INTEGER, qty INTEGER, src TEXT NOT NULL,
    PRIMARY KEY(market, key, t, src)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS candles_d1_market_t ON candles_d1(market, t);

-- src: 'ahf' | 'books' | 'mail' | 'qty_drop'; conf: 'high' | 'medium' | 'low'. day = floor(ms/86400000).
CREATE TABLE IF NOT EXISTS volume_d1(
    market TEXT NOT NULL, key INTEGER NOT NULL, day INTEGER NOT NULL,
    listed REAL, sold REAL, expired REAL, src TEXT NOT NULL, conf TEXT,
    method INTEGER,                      -- VOLUME_METHOD_VERSION of an estimated row (V24); NULL = 1 or confirmed
    unseen REAL,                         -- of sold, units estimated sold before first sight (ids, BZ45, V44)
    PRIMARY KEY(market, key, day, src)
);

-- Book-pair sales rate per item and hour (SPEC §3.3 sales_how), recomputed whole per hour at ingest; one row per
-- item and UTC day, the observed hours and their rates packed in `data` (a 0 hour is observed; schema 38). Read by
-- hand through the TEMP view `sales_h1`.
CREATE TABLE IF NOT EXISTS sales_h1d(
    market TEXT NOT NULL, key INTEGER NOT NULL, day INTEGER NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY(market, key, day)
) WITHOUT ROWID;

-- How each volume source observed a day, market-wide (SPEC §3.3.1): its kind ('ids' | 'groups' | 'own') and the
-- seconds it observed per UTC hour of the day (24 comma-separated values; NULL = the whole day).
CREATE TABLE IF NOT EXISTS volume_cover(
    market TEXT NOT NULL, day INTEGER NOT NULL, src TEXT NOT NULL, kind TEXT NOT NULL, covered TEXT,
    PRIMARY KEY(market, day, src)
) WITHOUT ROWID;

-- Listings that ended per item and day from auction lifetimes (SPEC §2.4, M33a): ended, how many of them expired, and
-- how many matched a new listing of the same key and units (a possible relist, measured only), in listings; then
-- (M33b) commodity cancels in listings and units (BZ40), and the endings of listings posted at the lowest price with
-- the share of them that left early and was no cancel, summed (BZ41), and 1 for an item in the commodities list.
CREATE TABLE IF NOT EXISTS lifetimes_d1(
    market TEXT NOT NULL, key INTEGER NOT NULL, day INTEGER NOT NULL, src TEXT NOT NULL,
    ended REAL NOT NULL, expired REAL NOT NULL, matched REAL NOT NULL,
    cancels REAL NOT NULL DEFAULT 0, cancelled REAL NOT NULL DEFAULT 0, t1_ended REAL NOT NULL DEFAULT 0,
    t1_left REAL NOT NULL DEFAULT 0, commodity INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(market, key, day, src)
) WITHOUT ROWID;

-- New listings' units per item and day by their position against the book at first sight: "<position>:<units>,...",
-- the position in thousandths of the lowest other price (SPEC §2.4, §3.3.2 u(p), BZ29).
CREATE TABLE IF NOT EXISTS new_listings_d1(
    market TEXT NOT NULL, key INTEGER NOT NULL, day INTEGER NOT NULL, src TEXT NOT NULL, positions TEXT NOT NULL,
    PRIMARY KEY(market, key, day, src)
) WITHOUT ROWID;

-- Units sold per item and day by the unit price they sold at, from auction lifetimes: "<price>:<units>,...", by
-- price, units to 3 decimals (SPEC §2.4 Sold prices, BZ52). Published as sold_med7 beside the ask medians.
CREATE TABLE IF NOT EXISTS sold_prices_d1(
    market TEXT NOT NULL, key INTEGER NOT NULL, day INTEGER NOT NULL, src TEXT NOT NULL, prices TEXT NOT NULL,
    PRIMARY KEY(market, key, day, src)
) WITHOUT ROWID;

-- The same by the clock hour of the snapshot that found the auctions gone (hour start, UTC ms), with each price's
-- clean units apart, those of endings that cannot have expired: "<price>:<units>:<clean>,..." (SPEC §2.4, BZ68;
-- schema 34). Kept 30 days; the price level reads it (§3.3).
CREATE TABLE IF NOT EXISTS sold_prices_h1(
    market TEXT NOT NULL, key INTEGER NOT NULL, hour INTEGER NOT NULL, src TEXT NOT NULL, prices TEXT NOT NULL,
    PRIMARY KEY(market, key, hour, src)
) WITHOUT ROWID;

-- Auction lifetimes carried from snapshot to snapshot (SPEC §2.4 "One snapshot at a time"; schema 31). Ingest's own:
-- the analysis never reads them. lifetime_state: the newest snapshot the carried state has seen, per market and source,
-- with the open auctions and tally rows it holds (a load that counts otherwise finds the state damaged, FM86).
CREATE TABLE IF NOT EXISTS lifetime_state(
    market TEXT NOT NULL, src TEXT NOT NULL, prev_at INTEGER NOT NULL, auctions INTEGER NOT NULL,
    tally_rows INTEGER NOT NULL,
    PRIMARY KEY(market, src)
) WITHOUT ROWID;

-- The auctions of that snapshot: units, expiry window (start, end] ms, unit price at the last sighting, the commodity
-- flag, tier 1 (NULL when its posting wasn't seen) and its posting gap (NULL when first seen in the first snapshot or
-- after a hole).
CREATE TABLE IF NOT EXISTS open_auctions(
    market TEXT NOT NULL, src TEXT NOT NULL, auction INTEGER NOT NULL, key INTEGER NOT NULL, qty INTEGER NOT NULL,
    win_start INTEGER NOT NULL, win_end INTEGER NOT NULL, price INTEGER NOT NULL, commodity INTEGER NOT NULL,
    tier1 INTEGER, posted_start INTEGER, posted_end INTEGER,
    PRIMARY KEY(market, src, auction)
) WITHOUT ROWID;

-- The early-leave tallies of the gaps that ended in the last 24 h (BZ44): listing-ms exposed, listings that left
-- early, and the flag the row is pooled by (D7).
CREATE TABLE IF NOT EXISTS leave_tallies(
    market TEXT NOT NULL, src TEXT NOT NULL, gap_end INTEGER NOT NULL, key INTEGER NOT NULL,
    exposed_ms INTEGER NOT NULL, leaves INTEGER NOT NULL, commodity INTEGER NOT NULL,
    PRIMARY KEY(market, src, gap_end, key)
) WITHOUT ROWID;

-- What each gap learned, per item (its LifeFlow, nonzero rows only), with its new listings' positions and its sold
-- prices as "<position or price>:<units>,..." with exact floats; kept 2 days, folded into the *_d1 rows and sales_h1.
CREATE TABLE IF NOT EXISTS gap_flows(
    market TEXT NOT NULL, src TEXT NOT NULL, gap_end INTEGER NOT NULL, key INTEGER NOT NULL,
    sold REAL NOT NULL, expired REAL NOT NULL, listed REAL NOT NULL, ended REAL NOT NULL,
    expired_listings REAL NOT NULL, matched REAL NOT NULL, cancelled REAL NOT NULL, cancels REAL NOT NULL,
    t1_ended REAL NOT NULL, t1_left REAL NOT NULL, commodity INTEGER NOT NULL, unseen REAL NOT NULL,
    positions TEXT NOT NULL, prices TEXT NOT NULL, clean TEXT,             -- clean: schema 34 (BZ68)
    PRIMARY KEY(market, src, gap_end, key)
) WITHOUT ROWID;

-- Every linked gap the ledger holds, with the item keys listed in either of its snapshots (comma-separated, ascending),
-- so the zero rows of volume_d1 and sales_h1 are folded too.
CREATE TABLE IF NOT EXISTS gap_seen(
    market TEXT NOT NULL, src TEXT NOT NULL, gap_end INTEGER NOT NULL, gap_start INTEGER NOT NULL, keys TEXT NOT NULL,
    PRIMARY KEY(market, src, gap_end)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS current(
    market TEXT NOT NULL, key INTEGER NOT NULL, price INTEGER, qty INTEGER, at INTEGER NOT NULL, src TEXT NOT NULL,
    PRIMARY KEY(market, key, src)
);

-- src: 'local' (your scan) | 'ahf' (Premium books); char_id NULL for ahf. kind: 'full' | 'partial'.
-- Only kind = 'full' with coverage 1 feeds volume diffs (§5.2).
-- sid: the integer id book_entries rows carry, so a text id isn't repeated on every row (V38).
CREATE TABLE IF NOT EXISTS scans(
    sid INTEGER PRIMARY KEY, scan_id TEXT NOT NULL UNIQUE, market TEXT NOT NULL, src TEXT NOT NULL, char_id TEXT,
    at INTEGER NOT NULL, kind TEXT NOT NULL, coverage REAL NOT NULL DEFAULT 1.0
);
CREATE INDEX IF NOT EXISTS scans_at ON scans(at);

CREATE TABLE IF NOT EXISTS book_entries(
    sid INTEGER NOT NULL, key INTEGER NOT NULL, price INTEGER NOT NULL, stack INTEGER NOT NULL,
    band INTEGER NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY(sid, key, price, stack, band)
) WITHOUT ROWID;

-- Event tables carry the addon's unique event_id (charId:timeMs:seq); ingest upserts on it (§5.2).
-- SPEC GAP: §3.2 keys auction_mail, purchases and crafts on (char_id, key|spell_id, at[, outcome]), but times
-- are whole seconds, so two sold mails or two buys of one item in the same second would collide. The event id
-- is their primary key instead, with the §3.2 natural key kept as an index.
CREATE TABLE IF NOT EXISTS auction_mail(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, key INTEGER NOT NULL, qty INTEGER, price INTEGER,
    outcome TEXT NOT NULL, at INTEGER NOT NULL, post_id TEXT   -- the post it resolved (SPEC §3.4.1)
);
CREATE INDEX IF NOT EXISTS auction_mail_char_key_at ON auction_mail(char_id, key, at, outcome);
CREATE INDEX IF NOT EXISTS auction_mail_post ON auction_mail(post_id);   -- a post's mails (T25, T26)

-- A disenchant and what it gave, "key,qty;..." by key (SPEC §2.2.1 disenchant, T18).
CREATE TABLE IF NOT EXISTS disenchants(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, key INTEGER NOT NULL, results TEXT NOT NULL,
    at INTEGER NOT NULL, action_id TEXT,
    expected_net REAL                    -- the matched action's expected net, copied at match time (T23); NULL = none
);

-- Gathering (SPEC §3.4E, M17). One loot window of farming loot, upserted by event id (GA13, FM41); source
-- 'mining' | 'herbalism' | 'skinning' | 'fishing' | 'monster'; login_ms the character's initial login; loot
-- "key,qty;..." by key, coin left out.
CREATE TABLE IF NOT EXISTS gather_events(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, at INTEGER NOT NULL, source TEXT NOT NULL,
    login_ms INTEGER NOT NULL, loot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS gather_events_char_at ON gather_events(char_id, at);
-- Confirmed farming sessions only (§3.4E.4), rebuilt from a character's stored events in one transaction; the
-- open candidate is derived at each page build. session_id is the first event's id; ended 'gap' | 'logout'.
CREATE TABLE IF NOT EXISTS farming_sessions(
    session_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL,
    units INTEGER NOT NULL, ended TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS farming_sessions_char ON farming_sessions(char_id, end_ms);
-- Units per item of a session, catalog or not.
CREATE TABLE IF NOT EXISTS farming_session_items(
    session_id TEXT NOT NULL, key INTEGER NOT NULL, qty INTEGER NOT NULL, PRIMARY KEY(session_id, key)
);
-- Manual rate overrides from the dashboard (§3.4E.5, SEC12), whole items per hour 1-10,000; a clear deletes the row.
CREATE TABLE IF NOT EXISTS manual_rates(
    char_id TEXT NOT NULL, key INTEGER NOT NULL, items_per_hour INTEGER NOT NULL, set_at INTEGER NOT NULL,
    PRIMARY KEY(char_id, key)
);

-- What holdings did that no event explains, per bag snapshot (SPEC §2.2.1, FM21, D51): delta units, + gained.
CREATE TABLE IF NOT EXISTS untracked(
    char_id TEXT NOT NULL, key INTEGER NOT NULL, at INTEGER NOT NULL, delta INTEGER NOT NULL,
    PRIMARY KEY(char_id, key, at)
);

-- Your sell record per item, as the last refresh or re-plan computed it, for the hourly status pass (M8).
CREATE TABLE IF NOT EXISTS sell_records(
    market TEXT NOT NULL, key INTEGER NOT NULL, sold INTEGER NOT NULL, expired INTEGER NOT NULL, streak INTEGER NOT NULL,
    lowest_expiries INTEGER NOT NULL, undercut_last INTEGER NOT NULL, not_selling INTEGER NOT NULL,
    PRIMARY KEY(market, key)
);

-- Gold taken from a sold mail (SPEC §2.2.1 payout, T17): the sold mail it paid and the profit it realized,
-- set once by the tracking pass (copper; NULL until then).
CREATE TABLE IF NOT EXISTS payouts(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, key INTEGER NOT NULL, qty INTEGER, money INTEGER,
    at INTEGER NOT NULL, mail_id TEXT, realized REAL, deposit INTEGER   -- the invoice's deposit, when captured
);
CREATE INDEX IF NOT EXISTS payouts_mail ON payouts(mail_id);   -- the payout of a sold mail (T26)

-- expected_net: the matched action's expected net, copied at match time (T23); NULL = none.
-- sold_units / returned_units: the units its sold mails took and its expired or cancelled mail brought back; a
-- commodity sells in parts, so a post resolves once they make its stack (T25).
CREATE TABLE IF NOT EXISTS posts(
    post_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, market TEXT, key INTEGER NOT NULL, stack INTEGER,
    price INTEGER, cost_each REAL, p_at_post REAL, duration_h INTEGER, deposit INTEGER, at INTEGER NOT NULL,
    outcome TEXT, resolved_at INTEGER, action_id TEXT, event_id TEXT UNIQUE, confirmed INTEGER NOT NULL DEFAULT 0,
    expected_net REAL, sold_units INTEGER NOT NULL DEFAULT 0, returned_units INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS purchases(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, key INTEGER NOT NULL, qty INTEGER, price INTEGER, source TEXT,
    at INTEGER NOT NULL, action_id TEXT, confirmed INTEGER NOT NULL DEFAULT 0,
    expected_net REAL                    -- the matched action's expected net, copied at match time (T23); NULL = none
);
CREATE INDEX IF NOT EXISTS purchases_char_key_at ON purchases(char_id, key, at);

CREATE TABLE IF NOT EXISTS crafts(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, spell_id INTEGER NOT NULL, count INTEGER, cost_each REAL,
    at INTEGER NOT NULL, action_id TEXT,
    expected_net REAL                    -- the matched action's expected net, copied at match time (T23); NULL = none
);
CREATE INDEX IF NOT EXISTS crafts_char_spell_at ON crafts(char_id, spell_id, at);

-- Columns per §3.2 (mail_sent), following §2.2.1.
CREATE TABLE IF NOT EXISTS mail_sent(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, to_char TEXT NOT NULL, key INTEGER NOT NULL,
    qty INTEGER, at INTEGER NOT NULL, action_id TEXT,
    confirmed INTEGER NOT NULL DEFAULT 1     -- 0: sent, not yet confirmed by MAIL_SEND_SUCCESS (A75)
);

-- SPEC GAP: §3.2 has no table for skip events (§2.2.1). Each is kept here, so an action that doesn't exist yet
-- (or is re-planned later) can still be marked skipped when it appears; ingest marks an existing one at once.
CREATE TABLE IF NOT EXISTS skips(
    event_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, action_id TEXT NOT NULL, at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS skips_action ON skips(action_id);

CREATE TABLE IF NOT EXISTS cost_basis(
    key INTEGER PRIMARY KEY, qty INTEGER NOT NULL DEFAULT 0, total_cost INTEGER NOT NULL DEFAULT 0,
    untracked_qty INTEGER NOT NULL DEFAULT 0
);

-- The last six columns are timed mat buys (SPEC §3.4B, schema 36): a waiting AH buy's target (copper), 'w' waits
-- or 'g' gave up, the evidence (returns in 7 days, median hours), a stock buy's further uses (TB3), and a craft's
-- net at the target (copper, half up). NULL when they do not apply. No comma in a comment near the end of the
-- column list: SQLite's DROP COLUMN cuts back to the last comma, and the migration tests drop these columns.
CREATE TABLE IF NOT EXISTS actions(
    action_id TEXT PRIMARY KEY, run_at INTEGER, slot_ms INTEGER, char_id TEXT, kind TEXT, key INTEGER,
    qty INTEGER, price INTEGER, expected_net REAL, conf REAL, status TEXT, done_qty INTEGER, done_at INTEGER,
    parent_id TEXT, window_start_ms INTEGER, window_end_ms INTEGER, anchor_net REAL, anchor_window_ms INTEGER,
    replaces_id TEXT, week_start_ms INTEGER, peak_ms INTEGER, source TEXT,  -- source: buys, 'vendor' | 'ah' (D41)
    duration_h INTEGER,                   -- posts: the auction duration, hours (EX9)
    to_char TEXT,                         -- mail: the recipient; char_id is the sender (C22)
    cand_id TEXT,                         -- the funded candidate whose opportunity made it; NULL for your stock's rest (M14)
    paid INTEGER,                         -- what expected_net takes off for the units in copper; NULL = 0 (EX22)
    limit_price INTEGER, buy_timing TEXT, cheap_times INTEGER, cheap_wait_h INTEGER, stock_uses INTEGER, net_target INTEGER,
    relists INTEGER, value_kind TEXT
);

-- Staging twin of actions for the atomic swap after a full refresh (§3.1.1, §5.2).
CREATE TABLE IF NOT EXISTS plan_new(
    action_id TEXT PRIMARY KEY, run_at INTEGER, slot_ms INTEGER, char_id TEXT, kind TEXT, key INTEGER,
    qty INTEGER, price INTEGER, expected_net REAL, conf REAL, status TEXT, done_qty INTEGER, done_at INTEGER,
    parent_id TEXT, window_start_ms INTEGER, window_end_ms INTEGER, anchor_net REAL, anchor_window_ms INTEGER,
    replaces_id TEXT, week_start_ms INTEGER, peak_ms INTEGER, source TEXT, duration_h INTEGER, to_char TEXT,
    cand_id TEXT, paid INTEGER,
    limit_price INTEGER, buy_timing TEXT, cheap_times INTEGER, cheap_wait_h INTEGER, stock_uses INTEGER, net_target INTEGER,
    relists INTEGER, value_kind TEXT
);

-- Unfunded portfolio candidates and the reason they were left out (SPEC §3.4D.6), swapped in with the plan.
-- list: 'today' | 'week'; reason: the D.6 status; data: the candidate as engine.portfolio.candidate_to_json.
CREATE TABLE IF NOT EXISTS alternatives(
    market TEXT NOT NULL, cand_id TEXT NOT NULL, char_id TEXT NOT NULL, list TEXT NOT NULL, reason TEXT NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY(market, cand_id)
);
CREATE TABLE IF NOT EXISTS alternatives_new(
    market TEXT NOT NULL, cand_id TEXT NOT NULL, char_id TEXT NOT NULL, list TEXT NOT NULL, reason TEXT NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY(market, cand_id)
);

-- What the addon files carry of the portfolio (SPEC §3.5 `K`, `portfolio`, `positions`, M11), swapped in with the plan.
-- export_candidates: the exported candidates in export order (pos 0 first: the funded in funding order, then the
-- alternatives by adjusted profit, candidate_export in all); status: '' funded, else the D.6 status; adjusted: float
-- copper; data: engine.portfolio.candidate_to_json. portfolio_snapshot: recommend.portfolio.snapshot_data as JSON.
CREATE TABLE IF NOT EXISTS export_candidates(
    market TEXT NOT NULL, pos INTEGER NOT NULL, cand_id TEXT NOT NULL, status TEXT NOT NULL, adjusted REAL NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY(market, pos)
);
CREATE TABLE IF NOT EXISTS export_candidates_new(
    market TEXT NOT NULL, pos INTEGER NOT NULL, cand_id TEXT NOT NULL, status TEXT NOT NULL, adjusted REAL NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY(market, pos)
);
CREATE TABLE IF NOT EXISTS portfolio_snapshot(market TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS portfolio_snapshot_new(market TEXT PRIMARY KEY, data TEXT NOT NULL);

-- Positions (SPEC §3.4D.9, M14): gold you actually committed, opened when a confirmed purchase or craft matched a
-- funded opportunity's action; never replaced by a re-plan. position_id is the opening event's id. state is one of
-- D.9's eight; cost_total and cost_left integer copper (cost_left: units held, listed, in the mail or sold but not yet
-- paid out; its sum over open positions is the committed capital, D.1); expected_net_open, expected_net_now and
-- realized float copper; next_action the text the pages show. Kept 90 days after closed_at.
CREATE TABLE IF NOT EXISTS positions(
    position_id TEXT PRIMARY KEY, char_id TEXT NOT NULL, market TEXT, cand_id TEXT, strategy TEXT, key INTEGER NOT NULL,
    state TEXT NOT NULL, opened_at INTEGER NOT NULL, units INTEGER NOT NULL, units_left INTEGER NOT NULL,
    cost_total INTEGER NOT NULL, cost_left INTEGER NOT NULL, expected_net_open REAL, expected_net_now REAL,
    target_window_ms INTEGER, latest_window_ms INTEGER, next_action TEXT, realized REAL NOT NULL DEFAULT 0,
    closed_at INTEGER
);
-- A position's lots: the matched purchase or craft events, upserted by event id (PO8). unit_cost integer copper.
CREATE TABLE IF NOT EXISTS position_lots(
    position_id TEXT NOT NULL, event_id TEXT NOT NULL, units INTEGER NOT NULL, unit_cost INTEGER NOT NULL,
    at INTEGER NOT NULL, PRIMARY KEY(position_id, event_id)
);
CREATE INDEX IF NOT EXISTS position_lots_event ON position_lots(event_id);

-- rule: 'no_buy' | 'ignore' | 'keep' | 'none' (tombstone); source: 'dashboard' | 'addon'.
CREATE TABLE IF NOT EXISTS item_rules(
    key INTEGER PRIMARY KEY, rule TEXT NOT NULL, set_at INTEGER NOT NULL, source TEXT
);

-- Items a character keeps for itself (SPEC §3.4.3); qty -1 keeps every unit. Set in game only.
CREATE TABLE IF NOT EXISTS reserves(  -- set_at / source: newest wins (S15); qty 0 = cleared
    char_id TEXT NOT NULL, key INTEGER NOT NULL, qty INTEGER NOT NULL, set_at INTEGER, source TEXT, PRIMARY KEY(char_id, key)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS characters(
    id TEXT PRIMARY KEY, name TEXT, realm TEXT, faction TEXT, market TEXT, class TEXT, level INTEGER,
    gold INTEGER, updated INTEGER
);

CREATE TABLE IF NOT EXISTS professions(
    char_id TEXT NOT NULL, profession TEXT NOT NULL, skill INTEGER, max_skill INTEGER,
    PRIMARY KEY(char_id, profession)
);

CREATE TABLE IF NOT EXISTS recipes(
    profession TEXT NOT NULL, spell_id INTEGER NOT NULL, product_key INTEGER, yield_min INTEGER,
    yield_max INTEGER, skill_req INTEGER, cooldown_s INTEGER,
    PRIMARY KEY(profession, spell_id)
);

CREATE TABLE IF NOT EXISTS reagents(
    profession TEXT NOT NULL, spell_id INTEGER NOT NULL, key INTEGER NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY(profession, spell_id, key)
);

CREATE TABLE IF NOT EXISTS known_recipes(
    char_id TEXT NOT NULL, spell_id INTEGER NOT NULL,
    PRIMARY KEY(char_id, spell_id)
);

-- When each character can use a cooldown spell again (SPEC §3.4F.3, schema 33): source 'g' = the game reported
-- it, 'c' = the addon saw the cast; the newer observed_ms wins.
CREATE TABLE IF NOT EXISTS recipe_cooldowns(
    char_id TEXT NOT NULL, spell_id INTEGER NOT NULL, ready_at_ms INTEGER NOT NULL,
    source TEXT NOT NULL, observed_ms INTEGER NOT NULL,
    PRIMARY KEY(char_id, spell_id)
);

-- SPEC GAP: §3.2 has no table for SavedVariables' vendorReagents (keys a merchant was seen selling, §3.4B).
CREATE TABLE IF NOT EXISTS vendor_reagents(
    key INTEGER PRIMARY KEY
);

-- location: 'bags' | 'bank' | 'mail'.
CREATE TABLE IF NOT EXISTS inventory(
    char_id TEXT NOT NULL, location TEXT NOT NULL, key INTEGER NOT NULL, qty INTEGER NOT NULL, bound INTEGER NOT NULL,
    PRIMARY KEY(char_id, location, key, bound)
);

-- What each character wears (SPEC §2.2.1 equipped gear, S37): every row of one character carries its snapshot's
-- time, and a newer snapshot replaces them all. Read only by the AI assistant's query tool (§3.8.5); not stock.
CREATE TABLE IF NOT EXISTS equipment(
    char_id TEXT NOT NULL, slot INTEGER NOT NULL, key INTEGER NOT NULL, item_id INTEGER NOT NULL, ilvl INTEGER NOT NULL,
    at INTEGER NOT NULL,
    PRIMARY KEY(char_id, slot)
);

-- SPEC GAP: §3.2 keys own_auctions on (char_id, key, price, stack); band is part of the key here, because the
-- same stack at the same price can be posted twice with different time left.
CREATE TABLE IF NOT EXISTS own_auctions(
    char_id TEXT NOT NULL, key INTEGER NOT NULL, price INTEGER NOT NULL, stack INTEGER NOT NULL, band INTEGER NOT NULL,
    count INTEGER, seen INTEGER, end_ms INTEGER,         -- end_ms: the group's soonest end (S16)
    PRIMARY KEY(char_id, key, price, stack, band)
);

-- SPEC GAP: §3.2 doesn't say where each snapshot's capture time lives. One row per character and place
-- ('bags' | 'bank' | 'mail' | 'auctions'), so an older SavedVariables file never overwrites a newer snapshot,
-- even an empty one (§2.2.1).
CREATE TABLE IF NOT EXISTS snapshots(
    char_id TEXT NOT NULL, location TEXT NOT NULL, at INTEGER NOT NULL,
    PRIMARY KEY(char_id, location)
);

-- last_hour = floor(ms/3600000) of the newest hour handled; last_d1/last_volume = day numbers.
CREATE TABLE IF NOT EXISTS sync_state(
    market TEXT PRIMARY KEY, last_hour INTEGER, last_d1 INTEGER, last_volume INTEGER, live_since INTEGER,
    last_run INTEGER
);

-- Market intelligence (§5.0): one versioned JSON document per market, swapped in by a full refresh.
CREATE TABLE IF NOT EXISTS intel(
    market TEXT PRIMARY KEY, schema_version INTEGER NOT NULL, body TEXT NOT NULL, built INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS intel_new(
    market TEXT PRIMARY KEY, schema_version INTEGER NOT NULL, body TEXT NOT NULL, built INTEGER NOT NULL
);

-- Precomputed dashboard pages (SPEC §3.5): one JSON payload per page and market, swapped in by a full refresh.
CREATE TABLE IF NOT EXISTS views(
    page TEXT NOT NULL, market TEXT NOT NULL, body TEXT NOT NULL, built INTEGER NOT NULL,
    PRIMARY KEY(page, market)
);
CREATE TABLE IF NOT EXISTS views_new(
    page TEXT NOT NULL, market TEXT NOT NULL, body TEXT NOT NULL, built INTEGER NOT NULL,
    PRIMARY KEY(page, market)
);

-- Status page lines (§3.2): one per topic (e.g. 'lost:<market>', 'format:snapshot'); level 'info' | 'warn' | 'error'.
-- kind names the message; data holds its structured fields as JSON (ms ranges, counts, hours), rendered by views.
CREATE TABLE IF NOT EXISTS status(
    topic TEXT PRIMARY KEY, level TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL, at INTEGER NOT NULL
);

-- An hour whose file failed (truncated, bad JSON, 404). Retried on later runs; 3 in a row → Status "bad file".
CREATE TABLE IF NOT EXISTS fetch_failures(
    market TEXT NOT NULL, hour INTEGER NOT NULL, failures INTEGER NOT NULL, last_error TEXT, last_at INTEGER,
    PRIMARY KEY(market, hour)
);

-- AHledger's price table aggregates, as they came (SPEC §2.3): stored, read by nothing (SRC11). updated = Unix s;
-- prices copper, per_day_x10 tenths of a unit a day; NULL = the field was empty.
CREATE TABLE IF NOT EXISTS ahledger_rows(
    market TEXT NOT NULL, key INTEGER NOT NULL, updated INTEGER NOT NULL, median INTEGER, m7 INTEGER, m30 INTEGER,
    lo INTEGER, hi INTEGER, per_day_x10 INTEGER,
    PRIMARY KEY(market, key)
) WITHOUT ROWID;

-- Per market and remote source (SPEC §3.2): the last ETag, the source's own `updated` (ms), the last fetch (ms) and
-- the backfill's resume point (JSON). A failure never clears it.
CREATE TABLE IF NOT EXISTS source_state(
    market TEXT NOT NULL, src TEXT NOT NULL, etag TEXT, updated_ms INTEGER, fetched_ms INTEGER, checkpoint TEXT,
    PRIMARY KEY(market, src)
);

-- UTC hours (floor(ms/3600000)) with at least one complete observation, per source (SPEC §3.5 Data coverage).
CREATE TABLE IF NOT EXISTS observed_hours(
    market TEXT NOT NULL, src TEXT NOT NULL, hour INTEGER NOT NULL,
    PRIMARY KEY(market, src, hour)
) WITHOUT ROWID;
