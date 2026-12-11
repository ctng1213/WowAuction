# Architecture

The high-level design: components, boundaries and data flows, kept current with every milestone. The detail lives in [SPEC.md](SPEC.md) (§5.0 components and contracts, §5.2 failure modes, §3.2 storage, §4.0 the app/addon split); this page is the map. Diagrams are Mermaid.

Maintenance rule (CLAUDE.md "How work is run"): a milestone that adds, removes or re-routes a component, a table family, a source or a contract updates this page in the same commit. The orchestrating model does it, never a routine subagent.

## 1. Components

Two programs and three data sources, talking only through files and versioned contracts.

```mermaid
flowchart LR
  subgraph Sources
    AHF[auctionhouse.fyi API + CDN<br/>hour/day candles, snapshot, Premium books]
    AHL[AHledger API<br/>price table, per-item history]
    Game[WoW: Forever client]
  end

  subgraph Addon["AHProfit (Lua, in game)"]
    Adapter[Core/Adapter*.lua<br/>every WoW API call]
    Capture[Capture/*<br/>events: purchases, posts, mail, crafts, loot, professions, inventory]
    Scan[Scan/Replicate.lua<br/>full AH scan -> order book]
    AEngine[Engine/*<br/>ports of Python formulas]
    Reselect[Recommend/*<br/>live reselection, graph repricing]
    UI[UI/*<br/>Portfolio tab, panel, tooltip]
    SV[(SavedVariables<br/>AHProfit.lua)]
    DataFiles[(AHProfit_Data/<br/>MarketIntelligence.lua, PortfolioPlan.lua)]
  end

  subgraph AHSync["AHSync (Python, desktop)"]
    Collect[collect/<br/>provider adapters, catch-up, scans]
    DB[(SQLite data/ahsync.db<br/>history, state, intelligence, plan)]
    Analysis[analysis/market.py<br/>statistics, patterns, volume]
    Intel[intel/<br/>MarketIntelligence contract + store]
    State[state/<br/>SavedVariables importer, journal, positions, sessions]
    Recommend[recommend/<br/>portfolio plan, pages, passes]
    Engine[engine/<br/>pure formulas and views]
    Export[export/<br/>addon data files]
    Web[web/ + app/<br/>dashboard server, refresh, scheduler]
    Shell[ahsync_app/ shell, setup, window, tray, start at login built M22–M24;<br/>update check and download built M25, install built M27<br/>around run; SPEC §3.7]
  end

  subgraph Cloud["Market cloud (AWS us-east-1; planned M30–M31, SPEC §2.4)"]
    BAPI[Blizzard Game Data API<br/>ruleset 2 · the Horde house · hourly Last-Modified]
    Collector[ahcloud/collector.py, built M30<br/>Lambda every 15 min · If-Modified-Since]
    Raw[(S3 data bucket, built M30: raw/ + state/<br/>one gzipped envelope per snapshot, kept forever)]
    Analyzer[ahcloud/analyzer.py, built M31<br/>daily: ingest → analysis → baselines, history.db round trip<br/>since IS1: daily analysis only, history.db read-only<br/>hourly per raw object: reprice_item + last hour, no database]
    Ingest[ahcloud/ingest.py, built IS1, deployed IS3<br/>Lambda at :10 and :40 · the oldest 12 pending snapshots<br/>the one writer of history.db + state/ingest.json<br/>reads the database and the new raw; compact files only to replay]
    IntelS3[(S3 intel bucket, built M30<br/>MarketIntelligence JSON by sha256 + latest-schema.json, M31)]
    CF[CloudFront, built M30<br/>public, the intel bucket only]
    CW[CloudWatch: alarms → SNS email, built M30–M39, H1<br/>dashboard, built H1]
    StatusDoc[status/market.json, built H2<br/>ahcloud/status.py: SLAs, 12 weeks of hours<br/>after every analyzer run, from the three state files]
  end

  Phone[status.html, planned H3<br/>any browser, from CloudFront]

  Dashboard[localhost dashboard<br/>the app window, or a browser]
  MCPS[mcp/ server, built MC1–MC3, started by the Status card's Enable<br/>in AHSync, 127.0.0.1:8766 while enabled<br/>read-only: pages, item, SQL + in-memory market_stats]
  Bridge[ahsync-mcp bridge, built MC1<br/>stdio for Claude, key from data/mcp.json]
  Claude[Claude Desktop / Claude Code<br/>on the user's computer]
  GH[GitHub Releases, built M25<br/>update check, assets, SHA256SUMS]

  AHF -- until M35 --> Collect
  AHL -- until M35 --> Collect
  BAPI --> Collector
  Collector --> Raw
  Raw -- S3 event --> Analyzer
  Raw -- raw/ + state/, IS1 --> Ingest
  Ingest -- history.db + ingest.json, IS1 --> Raw
  Ingest -.metrics.-> CW
  Analyzer --> IntelS3
  IntelS3 --> CF
  CF -- collect/cloud_intel.py, built M32a --> Intel
  Collector -.metrics.-> CW
  Analyzer -.metrics.-> CW
  CW -- alarm states, 24 h error counts, H2 --> Analyzer
  Analyzer -- H2 --> StatusDoc -- H2 --> IntelS3
  CF -. planned H3 .-> Phone
  GH -- the update job in run, M25 --> Shell
  Shell -.planned.-> Web
  Shell -- installs the addon, M22 --> DataFiles
  Game --> Adapter --> Capture --> SV
  Game --> Adapter --> Scan --> SV
  SV --> State
  Collect --> DB
  State --> DB
  DB --> Analysis --> Intel --> DB
  DB --> Recommend --> DB
  Engine -.used by.-> Analysis
  Engine -.used by.-> Recommend
  DB --> Export --> DataFiles --> AEngine
  DataFiles --> Reselect --> UI
  DB --> Web --> Dashboard
  DB -- read-only, MC1 --> MCPS
  Claude -. stdio .-> Bridge -. 127.0.0.1 + key .-> MCPS
```

Boundaries that matter:

- `engine/` is pure: data in, numbers out, no I/O or clock. Every displayed number is made there (SPEC §8.5).
- I/O lives at the edges (`collect/`, `db/`, `history/`, `state/`, `intel/store.py`, `export/`, `web/`), each taking a transport, clock or database so tests inject fakes.
- The addon touches WoW only through `Core/Adapter*.lua`; the addon only looks up and compares, never computes history (SPEC §4.0, §5.1).
- Sources are interchangeable behind the source tag (`src`) on every stored row; analysis picks by rule, never by name (SPEC §2.2, §5.0).
- **Planned (M28–M35):** the market cloud runs the same `collect/observations.py`, `db/` and `analysis/` code over a SQLite file in S3, and publishes `MarketIntelligence`; AHSync fetches it and keeps only the personalization. `ahcloud/` imports `ahsync`; nothing imports it back (AR9). Summaries are public; raw and state are private; no install holds an AWS credential (SPEC §2.4).

## 2. Market data flow: sources to intelligence to the addon

```mermaid
flowchart TD
  AHF[AHF hour files, snapshot, Premium books] -->|src ahf, kind hourly / book| Store
  AHL[AHledger price table every 30 min<br/>per-item history backfill] -->|src ahledger (table), ahledger_h1 (hourly)| Store
  Scans[Your full scans from SavedVariables] -->|src local, kind book| Store
  Store[(candles_h1 / candles_d1 / current<br/>scans + book_entries<br/>volume_d1 + volume_cover<br/>observed_hours)]
  Store --> Reads[history/reads.py<br/>one bulk read per market]
  Reads --> Pick["one close per (item, hour):<br/>kind book > hourly > table,<br/>then local, then config rank"]
  Pick --> Analysis[analysis/market.py<br/>medians, percentiles, 168-slot patterns,<br/>seasonality, sell windows, sales volume]
  Analysis --> Intel[(intel: MarketIntelligence<br/>one ItemIntel per item, versioned)]
  Intel --> Plan[recommend/portfolio.py<br/>candidates, selection, accounting]
  Intel --> Export[export/market_lua.py<br/>MarketIntelligence.lua]
  Plan --> ExportPlan[export/plan_lua.py, portfolio_lua.py<br/>PortfolioPlan.lua]
  Export --> Addon[Addon: tooltip, panel, live reselection]
  ExportPlan --> Addon
```

**Planned (M31–M32, SPEC §2.4): the cloud market's path.** The same flow, with the left half in the cloud:

```mermaid
flowchart TD
  BAPI[Blizzard: auctions + commodities of the house<br/>src blizzard, kind book, ids] -->|every 15 min, new Last-Modified only| Raw[(S3 raw/ envelope)]
  Raw -->|daily 09:00 UTC| Ingest[collect/observations.ingest_snapshot<br/>into state/history.db from S3]
  Ingest --> Analysis[analysis/market.py, unchanged: the baselines]
  Analysis --> Doc[(S3 intel/: MarketIntelligence JSON by sha256, schema 14<br/>(compact: rows, run-length profiles; 13 and 14 published)<br/>+ latest-schema.json written last)]
  Raw -->|hourly, S3 event| Hourly[reprice_item + last_hour + recent ring<br/>over the latest document, no database]
  Hourly --> Doc
  Doc -->|CloudFront, public| Poll[collect/cloud_intel.py<br/>every 15 min, If-None-Match, sha256, schema]
  Poll --> IntelLocal[(intel store: staged, then live;<br/>a cloud document kept as its downloaded gzip,<br/>a local one gzipped (SM2c),<br/>parsed once per process, SM1)]
  IntelLocal -->|incremental update| Plan[recommend/portfolio.py]
  Scans[Your scans] -->|overlay cur only, IU6| Plan
```

**Built (the carry-forward lifetimes batch, `docs/plans/carry-forward-lifetimes.md`; SPEC §2.4 "One snapshot at a time"): inside Ingest.** `engine/lifetimes.step`; `collect/observations.ingest_snapshot` with `history/lifetime_store.py` (schema 31); `ahcloud/ingest.replay_from`. A scheduled run reads only the state (in the database) and the new raw; the compact store is the replay's input only, downloaded when a replay will run.

```mermaid
flowchart LR
  New[(raw/: the new snapshot)] --> Step[engine/lifetimes.step]
  State[(history.db: lifetime_state,<br/>open_auctions, leave_tallies)] --> Step
  Step -->|the next state| State
  Step -->|GapRecord| Ledger[(history.db: gap_flows, gap_seen<br/>kept 2 days)]
  Ledger --> Fold[collect/observations: the fold<br/>the open day + the last 7 hours]
  Fold --> Rows[(volume_d1 + cover, lifetimes_d1,<br/>new_listings_d1, sold_prices_d1, sales_h1,<br/>sold_prices_h1)]
  Rows --> Analysis[the 09:00 analysis, unchanged]
  Compact[(state/snapshots/: compact, 5 days)] -.replay only: a late snapshot,<br/>the cutover, a damaged state.-> Step
```

Rules encoded in this flow (SPEC references): the full refresh is the only heavy pass and runs once a day (§3.1.1); re-plans after a SavedVariables read touch only the plan and pages from the published intelligence, under one second (§3.1.2); publication is staging tables plus an atomic swap (§5.2); the addon files carry a schema and export version and the addon refuses mismatches (§3.5).

**Sudden movers (SPEC §3.3.7 and §3.5; `docs/plans/sudden-movers.md`; built MV1–MV4): the movers' path.** One pure rule in the analysis, one new field on the summary contract, one new page. The hourly path only carries the records forward. The page's rows at its lowest gate travel on to the addon in the market file's `MV` (planned AM1–AM3, `docs/plans/addon-movers.md`); the addon computes nothing new from them.

```mermaid
flowchart TD
  Hist[(history: candles_h1<br/>hourly closes and units, the 36 days the walk reaches)] -->|the daily full analysis,<br/>closes it already reads| Rule[engine/risers.py movers<br/>day medians, frozen baseline,<br/>up and down · built MV1, MV3]
  Rule --> Item[analysis/market.analyze_item<br/>movers_of → ItemIntel.movers · built MV3]
  Item --> Doc[(market summary schema 19<br/>movers per item, empty for most;<br/>18 and 19 published side by side · built MV3)]
  Doc -->|hourly reprice carries movers unchanged| Doc
  Doc -->|CloudFront, the existing poll| IntelLocal[(intel store)]
  IntelLocal --> Page[recommend/movers_page.py · built MV4]
  Catalog[data/gathering_catalog.json<br/>+ the recipes table] -->|Source tags, facts only| Page
  Page --> View[engine/movers_view.py stage<br/>gate, sort, tags, What to do, counts · built MV4]
  View --> Views[(views: movers)]
  Views -->|GET /api/views/movers,<br/>movers_view.render at each request| Dash[Dashboard: Sudden movers<br/>Risers / Fallers · built MV4]
  Views -->|addon_files.mover_rows:<br/>the 50g rows, addon_row strings| Export[export/market_lua.py<br/>MarketIntelligence.lua MV · built AM1]
  Export -->|/reload| Addon[Addon: Movers tab, tooltip line,<br/>login notice · UI/MoversView.lua, UI/MoversTab.lua · built AM2–AM3]
```

**Timed mat buys (SPEC §3.4B When mats are bought, §3.4F.10; `docs/plans/timed-buys.md`; TB1–TB4 built): the buy advice's path.** One pure rule, three new fields on the summary contract, six columns on the plan's actions. The plan stays stateless: every full refresh decides again.

```mermaid
flowchart TD
  Hist[(history: candles_h1<br/>the 7 days of hourly closes med7 reads)] -->|the daily full analysis| Facts[engine/buy_timing.py cheap_facts<br/>cheap_seen_ms, cheap_times7, cheap_wait_h · built TB1]
  Facts --> Doc[(market summary schema 20<br/>19 and 20 published side by side · built TB1)]
  Doc -->|CloudFront, the existing poll| IntelLocal[(intel store)]
  IntelLocal --> Plan[craft_plan.chain_actions + buy_timing.advise<br/>buy now, give up or wait; split buys; net_target;<br/>built TB2 · cooldown stock uses<br/>(stock_plan, kept held mats) built TB3]
  Plan --> Actions[(actions: limit_price, buy_timing, cheap_times,<br/>cheap_wait_h, stock_uses, net_target<br/>database schema 36 · built TB2)]
  Actions --> Pages[Do next, Week, the Craft page:<br/>plan_chains.advice_line, target_cells · built TB4]
  Actions --> Export[export/plan_lua.py<br/>six trailing action fields, export 13 · built TB4]
  Export -->|/reload| Addon[Addon: Craft tab, Portfolio row,<br/>Shopping list · UI/BuyAdvice.lua · built TB4]
```

## 3. Player data flow: the game to positions, history and rates

```mermaid
flowchart TD
  Game[Game events] --> Capture[Capture/*: purchases, posts, auction mail,<br/>payouts, crafts, disenchants, sent mail,<br/>loot (gather), professions, inventory snapshots]
  Capture --> SV[(SavedVariables AHProfit.lua<br/>events kept until ingested)]
  SV -->|file watcher, 2 s debounce| Importer[state/importer.py<br/>idempotent by event id; ingestedUntil per character]
  Importer --> Journal[(state tables: journal, inventory,<br/>own_auctions, cost_basis, gather_events)]
  Journal --> Tracking[recommend/tracking_pass.py<br/>match events to plan actions]
  Tracking --> Positions[engine/positions.py + state/positions.py<br/>open on a funded buy or craft, replay lots and events,<br/>reconcile against snapshots]
  Journal --> Sessions[engine/sessions.py + state/gathering.py<br/>farming sessions: 20 units confirm, 15 min ends]
  Positions --> Accounting[committed capital = cost left of open positions]
  Accounting --> Plan[the portfolio plan]
  Positions --> History[History page: expected vs realized per position]
  Sessions --> Gathering[Gathering page: items/hr, net gold/hr]
  Catalog[(data/cooldown_catalog.json<br/>curated; generated into Data/Cooldowns.lua)] -.built CD1.-> Cooldowns
  Journal -.built CD2: recipe_cooldowns.-> Cooldowns[engine/cooldowns.py + cooldowns_view.py<br/>states, groups, money; Cooldowns page at request time]
  Cooldowns -.built CD3: the CD export section.-> AddonCD[Addon Cooldowns tab: lookups only, built CD4]
  Importer -->|re-plan| Plan
  Plan --> Export[PortfolioPlan.lua]
  Export --> AddonLocal[Addon: local positions until AHSync reads them]
  Importer -.equipped gear: not stock, nothing re-plans.-> Gear[(equipment)]
  Gear --> Assistant[AI assistant: query tool only, SPEC §3.8.5]
```

Rules: a sale is never inferred from missing inventory alone (§3.4D.9); events are never deleted before AHSync has stored them (§2.2 pruning handshake); the addon's newer events win over an older snapshot until the next export (§4.0).

## 4. Scheduling and the dashboard

```mermaid
sequenceDiagram
  participant S as app/scheduler.py
  participant C as collect/
  participant R as app/refresh.py
  participant P as recommend passes
  participant W as web/server.py
  S->>C: hourly :06 store hour (AHF), every 30 min AHledger table
  S->>R: daily full refresh (analysis, intelligence, plan, pages, export)
  Note over S,R: SavedVariables changed -> state import -> re-plan -> pages -> export
  S->>P: hourly status pass (positions re-evaluated, Status lines)
  W->>W: GET pages serve stored JSON (<= 50 ms); POST only for risk tolerance and manual rates, Host/Origin/token checked
  Note over S,W: built M23: GET /setup, GET /api/app, POST /api/setup (web/setup_app.py, same checks); built M24: POST /api/autostart (AppHooks from the shell); built M25–M27 (§3.7): /api/update/{restart,auto,channel}
```

## 5. Storage families (SQLite)

| Family | Tables | Written by | Read by |
|---|---|---|---|
| Market history | `candles_h1d` and `sales_h1d` (hourly candles and sales packed one row per item and UTC day, schema 38; read and written through `history/hourly_store.py`, with TEMP views `candles_h1` and `sales_h1` for ad-hoc SQL, `history/hourly_sql.py`), `candles_d1`, `current`, `scans`, `book_entries`, `volume_d1`, `volume_cover`, `lifetimes_d1`, `new_listings_d1`, `sold_prices_d1` (built SP1a: the price each sold auction left at), `sold_prices_h1` (built SP2b: the same by hour, with the units that cannot have expired apart, 30 days), Ingest's own `lifetime_state`, `open_auctions`, `leave_tallies`, `gap_flows`, `gap_seen` (the carried lifetimes and their 2-day ledger, schema 31; never read by the analysis), `observed_hours`, `ahledger_rows`, `source_state`, `sync_state`, `fetch_failures` | `collect/` | `history/reads.py` |
| Items | `items` | `collect/` | everywhere, via the catalog |
| Intelligence | `intel` (+ `_new` staging; a cloud document's body is its gzip as downloaded, SM1; a local one's gzipped, SM2c) | `analysis/` via `intel/store.py`, `collect/cloud_intel.py` | `recommend/`, `export/`, `web/` (one parsed record per process, `IntelCache`) |
| Player state | inventory, journal (`purchases`, `posts`, `auction_mail`, `payouts`, `crafts`, `disenchants`, `mail_sent`), `professions`, `recipes`, `known_recipes`, `recipe_cooldowns` (built CD2), `equipment` (equipped gear; read only by the assistant), `characters`, `cost_basis`, `gather_events`, `farming_sessions`, `manual_rates`, `positions`, `position_lots` | `state/` | `recommend/`, `app/` |
| Plan and pages | `actions`, `alternatives`, `export_candidates`, `portfolio_snapshot`, `views` (+ `_new` staging), `item_rules`, `reserves`, `sell_records` | `recommend/` | `export/`, `web/` |
| Operations | `status`, `meta` (the `update.*` keys, M25), backups on disk, raw snapshots on disk, `<data>/updates/` (the verified download, M25) | all | Status page |

## 6. Distribution and runtime (M22–M27 built, SPEC §3.7)

Each part is marked built in the milestone that lands it; the rest is **planned**. The rule: one shared core, a thin layer per OS. `ahsync/` stays standard-library only; `ahsync_app/` is the one package allowed third-party imports (pystray, Pillow, pyobjc), and `ahsync_app/platform/` is the one place that knows the OS (convention test DR16).

### 6.1 The app shell and tray around `run()`

```mermaid
flowchart TD
  Start([AHSync.exe / AHSync.app<br/>or python -m ahsync_app]) --> Lock{lock<br/>data/ahsync.lock free?}
  Lock -- held --> Show[write data/ahsync.show, exit 0<br/>the running shell shows its window<br/>with --autostart: exit 0, nothing written, FM48]
  Lock -- taken --> Win[main thread: window.py<br/>one window created hidden, then the pywebview loop<br/>browser fallback FM56, DR29;<br/>no window: the tray's loop instead, FM61]
  Win -- the loop runs --> Tray[tray.py: pystray Icon.run_detached<br/>menu = tray.menu TrayState, DR12]
  Win -- the loop runs --> Cfg
  subgraph Worker["the worker thread (shell.Session)"]
    Cfg{config.toml exists?<br/>a bad wow_path is the Addon line of FM49, not setup}
    Cfg -- no --> Setup[web/setup_app.py, setup mode<br/>GET /setup, GET /api/app, POST /api/setup<br/>writes config.toml + key file, DR5–DR8]
    Setup --> Addon
    Cfg -- yes --> Addon[export/addon_install.py<br/>mirror AHProfit/, never the generated files<br/>Addon line, FM49]
    Addon --> Heal[autostart.py self-heal<br/>rewrite the login entry with the current exe<br/>refuse a translocated app, DR11]
    Heal --> Run[ahsync.__main__.run on its own thread<br/>Runtime should_stop = the stop event, AppHooks<br/>the worker ticks: show file, first open, tray state]
  end
  Tray -- Quit / Restart to update --> Stop[stop event set<br/>run returns at its next 5 s tick<br/>the worker removes the tray and destroys the window]
  Run --> Stop
  Stop --> Pending{verified update<br/>waiting in data/updates/?}
  Pending -- no --> Exit([exit 0])
  Pending -- yes --> Apply[platform.apply_update after the lock is released<br/>Windows: silent Inno Setup, relaunch<br/>macOS: swap helper, roll back on failure<br/>DR22, DR23, FM55]
  Apply --> Exit
```

**Built (M22):** the lock and the show file (FM48), the addon install (`export/addon_install.py`, FM49) and `run()` on a worker thread with the shell ticking on the main thread (`ahsync_app/shell.py`, `__main__.py`); no window or tray yet: a manual launch opens the browser once the dashboard answers, and a missing `config.toml` was refused until setup mode landed. **Built (M23):** setup mode (`web/setup_app.py` on the dashboard's port, with `server.py`'s Security checks; `app/setup.py` writes `AddOns`, `config.toml` and the key file; `app/wow_paths.py` detects and checks the folder), the hand-over to `run()`, and `GET /api/app` from `ahsync_app/app_info.py` in both modes. **Built (M24):** the window (`ahsync_app/window.py`) whose loop owns the main thread from the start, so setup shows in it too; the tray (`tray.py`) detached under it; the worker (`shell.Session`) running setup or the addon install, the self-heal (`autostart.py`) and `run()`; Quit and the stop file end the worker, which destroys the window; the browser fallback (FM56). The update half of the chart is planned.

From source `python -m ahsync` is unchanged (`./data`, `./config.toml`, no tray). The per-user folders come from `platform.current().app_dirs()`: `%LOCALAPPDATA%\AHSync` and `~/Library/Application Support/AHSync` (DR1).

### 6.2 The platform layer

```mermaid
flowchart LR
  subgraph Shared["shared, OS-free (tested once)"]
    ShellM[ahsync_app/shell.py]
    AutoM[ahsync_app/autostart.py]
    SetupM[ahsync/app/setup.py<br/>wow_paths.py]
    UpdM[ahsync/app/updater.py]
  end
  subgraph Platform["ahsync_app/platform/ (facts and thin writers)"]
    Base[base.py: Platform protocol, eleven members<br/>app_dirs, wow_candidates,<br/>autostart_enable / disable / enabled,<br/>restrict_file, run_location_problem,<br/>update_asset_name, verify_update, apply_update,<br/>ca_bundle]
    Win[windows.py<br/>LOCALAPPDATA, winreg Run key,<br/>Program Files WoW candidates,<br/>silent installer]
    Mac[macos.py<br/>Application Support, LaunchAgent plist (no launchctl),<br/>/Applications WoW candidates, translocation,<br/>codesign + Team ID, swap helper]
    Cur[__init__.py current<br/>the one sys.platform read]
  end
  ShellM --> Base
  AutoM --> Base
  SetupM --> Base
  UpdM --> Base
  Cur --> Win
  Cur --> Mac
  Win -.implements.-> Base
  Mac -.implements.-> Base
  Fakes[tests: fake Run key, plist folder,<br/>recorded run, fake filesystem] -.inject.-> Win
  Fakes -.inject.-> Mac
```

**Built (M22):** `base.py` (the protocol; the update members raised until M27, built since with `can_replace` and `forget_previous`), `app_dirs`, `wow_candidates`, `restrict_file` and `run_location_problem` in both modules, and `current()`; the guardrail DR16 in `tests/test_conventions.py`. **Built (M24):** the start-at-login members (Windows: the Run key through an injected `RunKey`; macOS: the LaunchAgent file alone) and `ahsync_app/autostart.py` over them.

Both OS modules are tested on every OS by injection (DR9–DR11, DR22, DR23), so a Windows-only CI run still tests the macOS adapter.

### 6.3 Update check, download and install

```mermaid
sequenceDiagram
  participant S as app/scheduler.py
  participant C as app/update_check.py
  participant GH as GitHub Releases
  participant E as engine/updates.py
  participant U as app/updater.py
  participant M as meta (update.*)
  participant Sh as ahsync_app/shell.py
  participant P as platform.current()
  S->>C: the update job, every 10 min from start, only with the app shell; sends at most daily (not within 24 h; never for 0.0.0 or update_check = false)
  C->>GH: stable: GET releases/latest · beta: GET releases?per_page=20 (If-None-Match)
  GH-->>C: 200 tag_name, html_url, assets · or 304 · or failure (FM52: one log line, "not checked …")
  C->>E: compare vX.Y.Z with the running version (numeric; suffixed tags ignored; never equal or older)
  E-->>C: newer? texts: "AHSync 0.4.0 is available · you run 0.3.1", pill
  C->>M: update.tag, update.url, update.etag, update.checked_ms
  alt auto_update on and newer
    U->>GH: GET SHA256SUMS, GET the OS asset (update_asset_name) into data/updates/*.part, rename
    U->>P: verify_update: hash against SHA256SUMS; macOS codesign --verify --deep --strict + Team ID (DR23)
    U->>M: update.downloaded → "AHSync 0.4.0 downloaded · installs at the next start · you run 0.3.1", pill "update ready · 0.4.0", Restart to update
  else failure (FM53)
    U->>M: delete the file · "Update to 0.4.0 failed: <reason> · still on 0.3.1 · tries again tomorrow"
  end
  Sh->>Sh: next start, or Restart to update (tray, POST /api/update/restart): run() returns, lock released
  Sh->>M: update.pending = 0.4.0
  Sh->>P: apply_update(path, exe): Windows silent Inno Setup + relaunch · macOS swap helper, roll back on failure (FM54, FM55)
  Sh->>Sh: next start: running the pending version → "Updated to AHSync 0.4.0 · today 06:02", else "Update to 0.4.0 failed · still on 0.3.1 · tries again tomorrow"
```

Channel rule (DR25, DR26): the stable channel sees only promoted releases (`releases/latest` skips pre-releases); the beta channel takes the highest `vX.Y.Z` of the list, pre-releases included; switching back never downgrades.

**Built (M25):** the check (`app/update_check.py`, one plain GET through the transport, never `ApiClient`: no AHF key, no retries), the texts (`engine/updates.py`), the download and hash check (`app/updater.py`; the platform's `update_asset_name`; `verify_update` accepted until M27), the state in `meta` `update.*`, read by `GET /api/app`, the Status card (`app_view.app_card` in the Status payload), the top bar's pill and the tray (`DashboardApp.tray_facts`); the toggles `POST /api/update/auto` and `/api/update/channel`, shared with the tray through `AppHooks.dashboard_ready`. **Built (M27):** the install half. `ahsync_app/shell.install_waiting` runs at a start before `run()`, or after `Session.run()` returns and the lock is released when Restart to update was asked (never on any other quit, FM78), reopening the database with `open_server_db` (no migration); it sets `update.pending` through `app/installer.install` and hands the verified download to the platform's `apply_update` (Windows: silent Inno Setup with relaunch; macOS: the `swap.sh` helper with roll-back). `installer.settle` runs first in every update job and records `updated_to`/`updated_ms` or the failed install at the next start. The platform gained `can_replace(exe)` (FM54, `update.cant_replace`) and `forget_previous(exe)`, so the protocol has thirteen members; `verify_update(path, exe)` does the macOS `codesign` and Team ID check. Restart to update (the tray, `POST /api/update/restart`) sets the stop event, so the same path runs.

### 6.4 CI, build, release and promote

Built (M26): `tools/build.py`, `tools/promote.py`, `packaging/`, the `build` and `release` jobs and `promote.yml`. The signed path is unverified until the first tag.

```mermaid
flowchart LR
  Push[push / pull request] --> Test[job test<br/>windows-latest + macos-15<br/>Python 3.12, Lua 5.1, pwsh tools/test.ps1]
  Test -- pull request, main, tag v*, workflow_dispatch --> Policy[tools/build.py policy, DR19<br/>sign: tag or sign:true<br/>preflight: main once a v* tag exists<br/>unsigned: everything else]
  Policy --> Build[tools/build.py build, DR17<br/>write ahsync/version.py<br/>pyinstaller packaging/ahsync.spec]
  Build --> SignMac[macOS, mode sign only, DR18<br/>temp keychain, codesign Developer ID + hardened runtime<br/>notarytool submit --wait, stapler staple<br/>dmg signed, notarized, stapled too<br/>keychain deleted]
  Build --> Pack[one packaging step per OS<br/>Windows: Inno Setup → AHSync-ver-windows-x64-setup.exe<br/>macOS: make_dmg.sh → .dmg, ditto → .zip]
  SignMac --> Pack
  Pack --> Art[upload-artifact]
  Art -- tag v* only --> Rel[job release, DR28<br/>tools/build.py release: SHA256SUMS,<br/>gh release create vX.Y.Z --prerelease --generate-notes<br/>notes start with the INSTALL.md link]
  Rel --> Beta[(GitHub pre-release = beta<br/>only beta-channel installs update)]
  Beta -- user tests on the Windows PC and the Mac --> Promote[promote.yml, by hand<br/>tools/promote.py vX.Y.Z, DR27<br/>gh release edit --prerelease=false --latest]
  Promote --> GA[(latest release = GA<br/>stable installs update within a day)]
  Secrets[/GitHub secrets: MACOS_CERT_P12, MACOS_CERT_PASSWORD,<br/>APPLE_TEAM_ID, NOTARY_KEY_ID, NOTARY_ISSUER_ID, NOTARY_KEY_P8<br/>values never in the repo, logs or artifacts/] -.-> SignMac
  Secrets -.-> Policy
```

Nothing is rebuilt at promotion: friends get exactly the files the user tested. Windows stays unsigned (SmartScreen once, `INSTALL.md`); the Windows signing steps are no-ops that a certificate can fill later.

## 7. Change log of this page

- 2026-11-01: created at the AHledger batch (SPEC draft v0.7); reflects M1–M18 built and M19–M21 planned (AHledger source, kind-based precedence, coverage card, backfill).
- 2026-11-01: M19 built: the AHledger adapter (`collect/ahledger.py`), schema 24 (`ahledger_rows`, `source_state`, `observed_hours`), kind-based precedence (`collect/provider.py`), the 30-minute poll hook.
- 2026-11-01: M20 built: the Data coverage card (`engine/coverage.py`, read from `observed_hours` by `history/reads.py`, drawn on the Status page); no component or flow changed.
- 2026-11-01: M21 built: the AHledger history backfill (`collect/ahledger_backfill.py`), driven by the scheduler every 5 s and sharing the paced AHledger client with the table poll.
- 2026-11-01: packaging batch spec merge (SPEC §3.7, M22–M27 planned): §6 added with the app shell and tray around `run()`, the platform layer, the update check / download / install flow and the CI build / release / promote pipeline, all marked planned; §1 gains the `ahsync_app/` shell and GitHub Releases as dashed, planned nodes; §4 notes the planned endpoints; §5 the planned `meta` keys and `data/updates/`. Each milestone marks its part built here.
- 2026-11-01: plan review before M22: §6.1 corrected so setup mode is entered only when `config.toml` is missing (a bad `wow_path` is FM49's Addon line) and a `--autostart` launch that finds the lock held exits silently (FM48); no component changed.
- 2026-11-01: plan review: the dashboard shows in the app's own window (`ahsync_app/window.py`, pywebview) with the tray detached under its loop; a second launch signals the running shell through `data/ahsync.show` (§6.1).
- 2026-11-01: M22 built: the shell without window or tray (§6.1's lock, show file, addon install and worker thread), the platform layer's folder members (§6.2) and the CI `test` job (§6.4's first box); §1's shell node and its addon edge drawn built.
- 2026-11-01: M23 built: setup mode and its hand-over (§6.1), `GET /api/app` and `POST /api/setup` (§4), with `web/setup_app.py` as setup mode's own request handler next to `server.py`.
- 2026-11-02: M24 built: the window, the tray and start at login (§6.1 redrawn: the window's loop takes the main thread first and setup, the addon install, the self-heal and `run()` move to the worker); `POST /api/autostart` through the shell's `AppHooks` (§4); the macOS login entry is the LaunchAgent file alone, no `launchctl` (§6.2).
- 2026-11-02: M26 built: §6.4's pipeline (the policy, the build per OS, the release, promote); the build job also runs on pull requests, unsigned; the dmg is signed and notarized itself before stapling.
- 2026-11-02: M25 built: §6.3's check and download half and GitHub Releases as a source of §1 (the update job in `run()`, only with the app shell); `meta` `update.*` and `<data>/updates/` in §5; the update toggles in §4.
- 2026-11-02: first Mac run fixes: the platform protocol's eleventh member `ca_bundle` (§6.2; TLS certificates for a build, FM58); the dashboard binds without a name lookup (FM59); the window accepts pywebview's `wkwebview` (FM60).
- 2026-11-03: without a window the tray's loop takes the main thread (§6.1, FM61); the shell holds the log for its whole run (FM62).
- 2026-11-03: the tray queues its AppKit work onto the main thread on macOS (FM65); the shared `NSApplication` of §6.1 is checked on the Mac.
- 2026-11-03: a tray click runs the shell's action on its own thread (§6.1, FM66).
- 2026-11-03: `ahsync_app/gui_thread.py` holds the main-thread queue the window and the tray share, and the Dock icon follows the window (§6.1, DR31).
- 2026-11-06: Blizzard cloud batch spec merge (SPEC §2.4, M28–M35 planned): §1 gains the market cloud subgraph (Blizzard API, collector, raw, analyzer, published summary, CloudFront) as dashed planned nodes, with the AHF and AHledger edges marked "until M34"; §2 gains the cloud market's path. Each milestone marks its part built here.
- 2026-11-06: the cadence split (SPEC §2.4, plan §1): the analyzer runs daily for the baselines and hourly for the state over one document; §1's analyzer node and §2's cloud path redrawn; horizons and regimes planned as M34, removal M35.
- 2026-11-06: M30 built: the stack (`infra/`), the collector and the stores (`ahcloud/`); two buckets (data private, intel served by CloudFront only), since an origin access control can't be scoped to a prefix; the analyzer's resources come with M31.
- 2026-11-06: M31 built: the analyzer (`ahcloud/daily.py`, `hourly.py`, `publish.py`, `analyzer.py`) and its stack resources; the hourly mode reprices through `analysis.market.reprice_item` (not `with_scan`, which doesn't reprice); the daily run carries the hourly fields.
- 2026-11-06: M32a built: AHSync reads the published summary (`collect/cloud_intel.py`, `app/cloud_job.py`), stages it with the re-plan and rewrites the addon files; ages count back from the document's `ages_at_ms`; in-game scans reprice.
- 2026-11-07: tooltip and flips spec merge (`docs/plans/tooltip-and-flips.md`, M36–M38 planned): the summary's schema 11 (`med14`, published beside 10 during the transition) drawn on §2's document node; no component or flow changes.
- 2026-11-07: M36 built: the summary is schema 11 (`med14`), published beside schema 10 (`ahcloud.publish.PUBLISHED_SCHEMAS`); the market file carries `med14` as its last field; the addon tooltip is laid out anew (no component or flow changes).
- 2026-11-07: M33a built: id volume comes from auction lifetimes (`engine/volume.lifetimes`, `collect/observations.recompute_id_days`), with two new market-history tables, `lifetimes_d1` (ended, expired and matched listings) and `new_listings_d1` (new listings' positions against the book, for the measured undercut share); the summary is schema 12, published beside 10 and 11. No component or flow changes.
- 2026-11-07: M39 built: a CloudWatch alarm for 3 hours without a published market summary (`NoMarketSummary`, FM77); no component or flow changes.
- 2026-11-07: M32b built: a cloud market's freshness pill (D100) and its Data coverage row from the summary's coverage (D99); A92 and BZ25 split off as M32c. No component or flow changes.
- 2026-11-07: M40 and M32c part 2 built: two contract changes on the addon boundary. The market file (`EXPORT_VERSION` 5) ends each item in `salesDays`; the addon's `itemNames` rows carry the game's vendor price and class, which the importer writes into the local catalog's gaps (`items.vendor_src`, schema 26), the cloud summary and AHF's list still winning. No component or flow changes.
- 2026-11-07: M27 built: the app installs its own updates. At the next start (or on Restart to update, after `run()` returns and the lock is released), `ahsync_app/shell.install_waiting` hands a verified download to the platform (Windows: silent Inno Setup with relaunch; macOS: the `swap.sh` helper with roll-back); the update job's `installer.settle` records the result at the next start. Restart to update (tray, `POST /api/update/restart`) stops the app the same way. No other component or flow changes.
- 2026-11-07: M33b-1 built: commodity cancels leave `sold` and sell-through is kept per lookback (`engine/sell_through.py`); the `lifetimes_d1` table gains cancels and tier-1 endings (schema 27), and the summary is schema 13 (published beside 10-12) with the inputs of the tooltip's new market lines. No component or flow changes.
- 2026-11-08: MS0 spec merge: the market simulator is planned (SPEC §8.10, SCENARIOS §6, `docs/plans/market-simulator.md`): test tooling under `tools/sim/` that feeds simulated raw snapshots to the unchanged cloud job and plan; no component, flow or contract changes.
- 2026-11-08: MS1 built: the market simulator's core (`tools/sim/`: the truth log, the seeded market model, Blizzard's snapshots and raw envelopes, the cloud job run in-process with a catalog stand-in); test tooling only, no component, flow or contract changes.
- 2026-11-08: SM1 built: a cloud summary is stored as its downloaded gzip and parsed once per process, the scheduler's and the dashboard's connections sharing one record (`intel/store.py` `IntelCache`; BZ42, BZ43).
- 2026-11-08: SM2a built: the cloud publishes only schema 13 (`ahcloud.publish.OLDEST_PUBLISHED`), since the releases that read 10 to 12 refuse documents of the summary's size; no component or flow changes.
- 2026-11-08: SM2b built: the summary is schema 14, the compact form (items as rows under `item_fields`, run-length profile strings), published beside 13; no component or flow changes.
- 2026-11-08: SM2c built: a local market's summary is stored gzipped in `intel.body`, as a cloud one is; no component or flow changes.
- 2026-11-10: cloud status spec merge (SPEC §2.4 The status page, H1–H3 planned, `docs/plans/cloud-status.md`): §1 gains CloudWatch (alarms built, the dashboard planned), the status document the analyzer writes to the intel bucket from the raw listing, both state files and CloudWatch's alarm states and error counts, and the public `status.html` served by CloudFront; all dashed planned edges.
- 2026-11-10: H1 built: the CloudWatch dashboard (`infra/dashboard.py`), `NoDailyBaselines` at 27 h and the new `AnalyzerSlowRun` alarm (over 12 min); no flow changes.
- 2026-11-08: BZ45's display (D106): the id pass stores each day's estimated unseen units (`volume_d1.unseen`, database schema 28) and the market summary carries `unseen_per_day` per item (summary schema 15, BZ49; published beside 13 and 14); the item detail reads it. A contract change on the summary; no component or flow changes. Deploy the cloud analyzer before the desktop release that reads schema 15.
- 2026-11-08: MS2 built: the simulator's fitting from collected raw (`tools/sim/fit.py`), the SM rows' measures against truth (`tools/sim/inference.py`) and the inference report (`tools/sim_report.py`); test tooling only, no component, flow or contract changes.
- 2026-11-08: MS3 built: paper trading in the simulator (`tools/sim/trader.py`, `scorers.py`, `decision.py`; `tools/sim_report.py decision`): synthetic characters write SavedVariables that AHSync imports, tracks and re-plans on, as in production; test tooling only, no component, flow or contract changes.
- 2026-11-08: MC0 (the AI assistant batch, `docs/plans/mcp-server.md`, SPEC §3.8): planned the `mcp/` server inside AHSync (127.0.0.1 only, only while enabled, read-only) and the `ahsync-mcp` bridge Claude launches; drawn dotted as planned.
- 2026-11-08: MC1 built: `ahsync/mcp/` (the protocol, `list_markets`, `get_page`, `item`, the server with its SEC19 checks and `mcp.json`, the stdio bridge); the app starts it at MC3.
- 2026-11-09: MC2 built: the data tools (`mcp/stats.py`: the in-memory `market_stats`; `mcp/query.py`: the guarded `query`, `describe_data`, `item_group_stats`); no new component or flow.
- 2026-11-09: MS4b-3 built: the simulator's characters farm (gather events) and SD9 reads the Gathering page (`tools/sim/decision_gathering.py`); test tooling only, no component, flow or contract changes.
- 2026-11-09: MS4b-2 built: the simulator's characters carry out crafts and SD10/SD11 are scored (`tools/sim/decision_crafts.py`); test tooling only, no component, flow or contract changes.
- 2026-11-09: MS4b-1 built: SD5, SD7, SD32, SD33 in the simulator's decision report (`tools/sim/decision.py`; a trader's first login); test tooling only, no component, flow or contract changes.
- 2026-11-09: MS4a built: the decision report's SD rows in the simulator (`tools/sim/decision.py`; price and demand shifts in `market.py`; hourly documents and login hours for the trader); test tooling only, no component, flow or contract changes.
- 2026-11-09: MC3 built: the Status card's Enable / Disable (`POST /api/mcp`, `web/settings.py`), `run()` starting the assistant server when `mcp_enabled`, and the bridge packaged (`ahsync-mcp.exe` on Windows, `--mcp` on macOS).
- 2026-11-09: MC3b built: the AI assistant card reads Claude Desktop's config, read-only, to say which file to change (`mcp/claude_config.py`, SPEC §3.8.1); no new component or flow.
- 2026-11-09: MC3c built: the finder looks in the Microsoft Store build's `Claude-Data` folder first and names an `mcpServers` put inside another section (SPEC §3.8.1, MCP22–MCP23); no new component or flow.
- 2026-11-09: sold-price fix spec merge (`docs/plans/sold-price.md`): planned `sold_prices_d1` in the market history, written at ingest beside `lifetimes_d1`, and summary schema 16's `sold_med7` and `sold_units7`, published and read by nothing until SP2.
- 2026-11-09: the AI assistant batch closed (MC0–MC3, `docs/plans/mcp-server.md` §10); the database's read-only edge to the server is drawn as built.
- 2026-11-09: SP1a built: `sold_prices_d1` written at ingest beside `lifetimes_d1` (`engine/lifetime_prices.py`, which also takes over the new listings' positions from `engine/volume.py`), and summary schema 16's `sold_med7` and `sold_units7` (published side by side with schemas 13–15); nothing reads them yet.
- 2026-11-09: SP1b built: `tools/sold_price_report.py` and the sold-price rows SM10, SM11, SM18 (`tools/sim/sold_prices.py`); test tooling only, no component, flow or contract changes.
- 2026-11-11: the cloud's ingest split spec merge (`docs/plans/cloud-ingest-split.md`): a planned Ingest Lambda (`ahcloud/ingest.py`, every 30 min, at most 12 snapshots a run) becomes the only writer of `state/history.db`, and the analyzer's daily mode becomes the analysis alone, reading the history; after the 2026-11-10 timeouts (LESSONS 2026-11-11).
- 2026-11-11: IS1 built (code and infrastructure in one milestone): `ahcloud/ingest.py` and the Ingest Lambda write the history; the analyzer's daily mode reads it and holds no secret; three Ingest alarms; deployed at IS3.
- 2026-11-11: H2 built: the analyzer writes `state/analyzer.json` and the public `status/<market>.json` (`ahcloud/status.py`) after every run, reading the three state files, the pointers and, from CloudWatch, the stack's alarm states and the last day's error, mismatch and refusal counts; the collector writes its state file on every run. Ingest is wired in as the third function.
- 2026-11-11: carry-forward lifetimes spec merge and its engine milestone (`docs/plans/carry-forward-lifetimes.md`): the lifetimes move from `engine/volume.py` to `engine/lifetimes.py`, where `lifetimes()` is now `step` folded over the snapshots (`LifeState`, `GapRecord`, `expiry.LeaveWindow`; VI8); the planned path inside Ingest is drawn in §2. No component or flow changes yet.
- 2026-11-11: carry-forward lifetimes, the history milestone: schema 31's carried state and per-gap ledger (`history/lifetime_store.py`); each snapshot steps the state and folds its day and recent hours from the ledger (`collect/observations`), replaying from the compact store only for a late snapshot, the cutover or a damaged state; `recompute_id_days` is gone. The Ingest diagram in §2 marks what is built.
- 2026-11-11: carry-forward lifetimes, the cloud milestone: a scheduled Ingest run downloads the database and the new raw only; compact snapshots only for a replay (`ahcloud/ingest.replay_from`), and the remote compact index is written from the remote listing; the rebuild cap is 15. The Ingest diagram in §2 is built.
- 2026-11-20: Cooldowns spec merge (CD0, `docs/plans/cooldowns.md`, SPEC §3.4F): §3 gains the planned curated cooldown catalog (`data/cooldown_catalog.json`, shipped in the addon as the generated `Data/Cooldowns.lua`), the ready times (`recipe_cooldowns`, from the addon's `cooldowns` field), `engine/cooldowns` and `cooldowns_view` behind a Cooldowns page built at request time, and the `CD` export section feeding an addon tab that only looks up; §5's player state gains `recipe_cooldowns`. Since 2026-12-01 the planner reads the catalog and the stored ready times (SPEC §3.4F.10).
- 2026-11-20: CD1 built: the curated cooldown catalog (`data/cooldown_catalog.json`, 15 rows) with its validation (`engine.cooldowns.catalog`) and Status line (`recommend.cooldowns_page`), generated into the addon as `Data/Cooldowns.lua` (`tools/gen_cooldown_data.py`, loaded by the `.toc`). The research corrected the design: transmutes need a Philosopher's Stone, and Elemental Fire has its own cooldown (LESSONS).
- 2026-11-20: CD2 built: the addon's cooldown reads (`Core/AdapterCooldowns.lua`) and ready times (`Capture/Cooldowns.lua`, the `cooldowns` field), ingested into `recipe_cooldowns` (schema 33). A "no time left" reading counts only once the client is trusted (D15). The in-game check is pending.
- 2026-11-20: CD3 built: `engine/cooldowns` states, money and Can Make, `engine/cooldowns_view` (staged at refresh, rendered at each request with the server's clock), the dashboard's Cooldowns page, and the market file's `CD` table with `EXPORT_VERSION` 8 on both sides; the shortlist carries every catalog item.
- 2026-11-20: a character stored without a realm folds into its real id: the addon's `Capture/Realmless.lua` in the saved file at login, then AHSync's `state/realmless` (with `Database.move_character`) first in the import of the file that shows it (SPEC §2.2.1, RL1–RL4).
- 2026-12-05: a renamed or deleted character is forgotten from the Characters page (`POST /api/forget_character`): `Database.forget_character` deletes its current state and keeps its history, and `state/forgotten` keeps its stale record in the saved file out of every later import until a newer login (SPEC §3.5, S29, S30, SEC25, D120).
- 2026-11-20: CD4 built: the addon's Cooldowns tab (`UI/CooldownsView.lua` rows from the stored data and the exported CD money, `UI/CooldownsTab.lua` frames, `WindowLines.CooldownLines`), refreshed by `Capture/Cooldowns.OnChange`.
- 2026-11-21: the sold-price review (`docs/plans/sold-price.md` §1d): SM20 (`tools/sim/price_rules.py`) paper-trades the candidate price levels; test tooling only, no component, flow or contract changes. SP2's single price level is drawn at its spec merge.
- 2026-11-22: SP2s (plan §1d items 28 and 29): the simulator's sellers refitted, the pattern world (`tools/sim/pattern_world.py`), SM20's falling regime and real-shaped commodity; test tooling only.
- 2026-11-21: SP2 spec merge (`docs/plans/sold-price.md` §3, SPEC §3.3): planned `sold_prices_h1` in the market history (the sold prices per hour, 30 days), summary schema 17's `level`, `level_source`, `level_units` and `sold_curve`, the market file's level, bounds and the next 24 hours of each item's pattern (a new `EXPORT_VERSION`), and `how` rebuilt against each hour's own week. The plan, the windows, the post price and the sell chance read the level in place of the ask medians; no component is added.
- 2026-11-22: SP2b built: `sold_prices_h1` (migration 34, from the ledger's new clean units), the rebuilt pattern (`engine/profile.centred_ratios`, W17) and summary schema 17's price level (`engine/lifetime_prices.price_level`); published, read by nothing until SP2c.
- 2026-11-22: SP2c built: every price recommendation reads the price level and its bounds (`contract.published_level`, `prices.post_price` PP5, `plan.slot_price` TT51, the buy-for-later low bound R35); the market file contract gains `level`, `low`, `high` and the shortlist's `H` rows (24 hours of `how`), `EXPORT_VERSION` 9 (EX25), read by `Core/Market.lua`, `Recommend/Options.lua`, `Recommend/Reselect.lua` and `UI/Tooltip.lua`.
- 2026-11-23: SP2d built: the sell chance reads the price level (`engine/sellprob.acceptance` and `accepted_demand`, P28): every simulated post's demand is cut above the hour's level through `analysis/market.NowBase`, `plan.SellFacts.sold_curve`, `contract.price_acceptance` and the exported curve built at the post price; SM21 (`tools/sim/acceptance.py`) and SM22 (`tools/sim/decision_buyer.py`) are built rows. No component, table or contract changes.
- 2026-11-25: sales profiles (plan `sales-profiles-proposal.md`): summary schema 18's `sales_profile` per item (`engine/sales_profile.py`, the busy line held 3 days), set by the analysis and read by the demand spread's gate (`sellprob.demand_spread`) through `contract.published_profile`. A contract change on the summary, no component or flow changes. Deploy the cloud analyzer before the desktop release that reads schema 18.
- 2026-11-25: the simulator's overdispersed demand (`tools/sim/market.Item.demand_noise`, a Gamma multiplier per 8 h block) and SM25 (sales-profiles proposal §6.1); test tooling only.
- 2026-11-28: the simulator's per-profile worlds (`tools/sim/profiles.py`) and the real equal-price order for commodity buyers (`tools/sim/market.Item.tie_order`); plan `sim-profiles.md` M1; test tooling only.
- 2026-11-29: Do next batch spec merge (SPEC §3.4D.11, planned): the Portfolio and Today views become one ranked list; a pure view rule `engine/do_next.py` with its Lua twin `UI/DoNext.lua` (shared scenarios), the `min_profit` exclusion in selection, `POST /api/min_profit`, and two trailing export fields (`oppNet` on `K` lines, the next-action kind on positions). No component or flow is re-routed; the diagrams change when those modules are built.
- 2026-11-30: Do next M1 built: `min_profit` in selection (`engine/eligibility.py`, split from `selection.py`; Lua `Portfolio.MinProfitReason` decided live in `Reselect.Status`), `POST /api/min_profit`, `oppNet` trailing on `K` and `minProfit` on the portfolio string (`EXPORT_VERSION` 11), and the early-purchase match rule in `engine/tracking.py`. No component or flow re-routed.
- 2026-11-30: Do next M2 built: the pure rule `engine/do_next.py` and its Lua twin `UI/DoNext.lua` (in the .toc after `UI/ViewModel.lua`), on shared scenarios and LP1 property cases; not wired to a page or the tab yet.
- 2026-11-30: Do next M3 built: the export's trailing fields for the list (each position's next-action kind, a timed buy's `costNow` on its `K` line, an item's `dataWeeks` on its `I` line; `CANDIDATE_SCHEMA_VERSION` 3) and tracking's early-purchase price from the staged candidates. No component or flow re-routed.
- 2026-11-30: Do next M4 built: the addon's Portfolio tab is the Do next list: `UI/PortfolioView.lua` feeds `UI/DoNext.lua` from the live reselection, the positions and the mail steps; `UI/DoNextLines.lua` (lines and hover text) and `UI/DoNextTab.lua` (its own pool of frames) are new, in the .toc after `UI/PortfolioView.lua` and `UI/WindowLines.lua`; the window opens at 640 × 480; event redraws wait for combat to end
- 2026-12-01: the planner respects cooldowns (CD34–CD39): `recommend/cooldown_catalog.py` (the catalog reader, split from `cooldowns_page.py`) feeds `engine.cooldowns.with_catalog` and `ready_by_key`; each cooldown craft claims a `cd:<crafter>:<group>` resource in selection; cooldown recipes are never intermediates.
- 2026-12-01: Do next M5 built: the Portfolio tab without a snapshot draws the Do next Now group from the plan's due actions and the addon's own options (`PortfolioView.OwnBuild`); the minimap's Now and Later lines come from the same list (`WindowLines.NowLater`); an early timed buy leaves the list through `Adapt.Unexecuted`.
- 2026-12-02: Do next M6 built: the dashboard's Portfolio page is the Do next list. `engine/do_next_view` stages its facts at the refresh and every re-plan (`recommend/portfolio_page`) and renders them per request with the clock (`web/server`, and `mcp/tools` as one ranked list), as the Cooldowns page does; the Not funded sub-page; the item detail's Best Buy / Best Sell Time list up to 3 windows a side (`engine/market_lines`). No component or flow re-routed.
- 2026-12-02: Do next M7 built: the dashboard's Today page is the Do next Now group, drawn per request from the Portfolio page's staged payload (`do_next_view.today_render`; `web/server` and `mcp/tools` read the Portfolio's view for `today`), so no Today payload is staged any more; `plan_views.today_view` and `portfolio_view`'s tiles and sections B and C are retired, `plan_pages` builds Week and Flip only. Re-routed: the Today page's source.
- 2026-12-03: Sudden movers spec merge (SPEC §3.3.7, §3.5; `docs/plans/sudden-movers.md`, MV1–MV5 planned): §2 gains the movers' path as planned nodes: `engine/risers.py` in the analysis, `movers` on the market summary (schema 19, published beside 18; the cloud analyzer deployed before the desktop release that reads it), `recommend/movers_page.py` and `engine/movers_view.py` feeding a new `movers` page. A contract change on the summary and a new page; no new table, source or write endpoint, nothing in the addon. Each milestone marks its part built here.
- 2026-12-03: Sudden movers MV1 built: `engine/risers.py` (`mover`, both directions) with RS1–RS12, RS14–RS21 and the invariants RS23, RS24. Nothing calls it yet; the analysis, summary schema 19 and the page stay planned (MV3, MV4).
- 2026-12-03: Sudden movers MV3 built: `analysis/market.movers_of` calls `risers.movers` (both directions, day medians once, over the 36 days the walk reaches) per item in the full analysis; `ItemIntel.movers` on the market summary, schema 19, published beside 18 by the existing `PUBLISHED_SCHEMAS`; the reader drops a malformed record for its item alone (FM93); the hourly reprice carries the records unchanged. The page stays planned (MV4).
- 2026-12-04: Sudden movers MV5: documents reconciled, every batch scenario built; no component changes. The cloud's daily analysis published the first schema-19 summary carrying movers (280 risers, 48 fallers through Dec 3).
- 2026-12-04: Sudden movers MV5: documents reconciled, every batch scenario built; no component changes. The cloud's daily analysis published the first schema-19 summary carrying movers (280 risers, 48 fallers through Dec 3).
- 2026-12-04: Sudden movers MV4 built: `recommend/movers_page` reads the summary's records, the Gathering catalog and the `recipes` table (`state.reads.recipe_professions`) at each re-plan; `engine/movers_view.stage` makes both lists and the per-gate counts into the `movers` view; the server applies the clock at each request (`movers_view.render`: the freshness pill, the stale state), as for Cooldowns; the dashboard's Sudden movers page sits between Flip and Gathering. Read only: no write endpoint (SEC24).
- 2026-12-04: Sudden movers in the addon, spec merge (SPEC §3.5 The movers, §4.3 Movers; `docs/plans/addon-movers.md`, AM1–AM4 planned): §2's movers path gains two planned nodes: the export copies the staged page's 50g rows into `MarketIntelligence.lua` (`MV`, `EXPORT_VERSION` 12), and the addon draws them in a Movers tab, a tooltip line and a login notice. A contract change on the market file; no new table, source, page or endpoint.
- 2026-12-05: Sudden movers in the addon AM1 built: `movers_view.stage` makes the addon's row strings (`addon_row`) beside the page; `export/addon_files.mover_rows` copies them into `MarketIntelligence.lua`'s `MV` (`EXPORT_VERSION` 12, inside the checksum); `Core/Market.lua` decodes both lists once when first asked (`Market.Movers`, `Market.MoverOf`), skipping a row it can't read (FM94). Nothing draws them yet (AM2–AM3).
- 2026-12-05: Sell-all M1 and M2 built (`docs/plans/sell-all.md`): the Craft page and On the AH pass the item's measured undercut share (D128); the price acceptance's tail ends at the 90th plus two thirds of the 75th–90th gap (`sellprob.with_tail`, P35). No component, table or contract changes.
- 2026-12-05: Sell-all spec merge (SPEC §3.3.2 Full value and sizing; M3–M7 planned): a planned pure pair `engine/sizing.py` ↔ `addon/AHProfit/Engine/Sizing.lua` (buyers, the buyer cap, the relist ladder and gate, full value, falling, not selling), read by the plan, flips, crafts, disenchant values, positions and the pages through `post_value`; a planned export 13 (M6) adds `postValue`, a buyers-per-window string and a falling flag to the market file and `relists;valueKind` to plan actions. The intelligence document does not change (schema 19).
- 2026-12-05: Sell-all M3 and M4 built: `engine/sizing.py`; the sell plan sizes held stock by buyers behind `post_value` (default "expected" until M7; `plan.sized_by_buyers`, relist posts, `PlanAction.relists` and `value_kind`); the simulator's `--post-value` and the SD35–SD37 rows (`tools/sim/decision_sizing.py`).
- 2026-12-05: Sell-all M5 built: flips, buys for later, crafts, missed peaks and the Craft page size by buyers and value in full behind `post_value`; the desktop reads the document's sell values through `intel.contract.valued` at its entry points (refresh, the position and status passes). No component, table or contract changes.
- 2026-12-05: Sell-all M6 built: the addon's twin `addon/AHProfit/Engine/Sizing.lua` (the arithmetic of `engine/sizing.py`; LP1 and `tests/scenarios/sizing.json` run both); `EXPORT_VERSION` 14: the market file's `postValue`, falling flags and `B` rows (the shortlist's buyer room for 24 hours, inside the checksum), the plan file's `relists;valueKind` from database schema 37 (`actions.relists`, `value_kind`); `Recommend/Options.lua` and `Reselect.lua` follow the file's mode (merged after timed buys TB4, which took export 13 and schema 36).
- 2026-12-05: Sell-all M7 built: the switch. `post_value` defaults to "full" (config, `PlanSettings`, `PostSizing`): every page and the addon value a post as every unit selling, sized to buyers; the money is renamed Profit / Net / ROI, a falling item's carries "exp." (the dashboard) or amber (the AH panel), a relist post says so, the tooltip has one money and `/ahp profit` is retired. No component, table or contract changes.
- 2026-12-05: Sell-all M7, second commit: a later window's chance queues only the listings still up at its start (`plan.post_chance`'s `after_h`, P36). Sell-all M8: documents reconciled (every planned mark built, the config sample, the plan's risks); the batch is complete. No component, table or contract changes.
- 2026-12-05: Timed mat buys spec merge (SPEC §3.4B When mats are bought, §3.4F.10; `docs/plans/timed-buys.md`, TB1–TB4 planned): §2 gains the buy advice's path as planned nodes: `engine/buy_timing.py` (`cheap_facts` in the analysis, `decide` in the plan), summary schema 20's `cheap_seen_ms`, `cheap_times7` and `cheap_wait_h`, six `actions` columns (database schema 36) and six trailing fields on the plan file's action rows.
- 2026-12-05: Timed mat buys TB4 built: the plan file's action rows end in the six timing fields (`EXPORT_VERSION` 13); `plan_chains.advice_line`, `wait_when` and `target_cells` write the buy lines and the second profit for Do next, Week and the Craft page; the addon's `UI/BuyAdvice.lua` writes them from the live scan's price (`WindowLines.NowPrice`) for the Craft tab, the Portfolio row and the Shopping list. No new component or table.
- 2026-12-05: Sudden movers in the addon AM2–AM3 built: `UI/MoversView.lua` makes every row, count, hover, tooltip and notice line; `UI/MoversTab.lua` draws the Movers tab (bar, rows' sub-lines, hover), runs `/ahp movers` and the login notice (PLAYER_LOGIN, then `Events.RunWhenSafe`); `TooltipView` places the Mover line after Price history. The Adapter gained `ItemLink` and extra lines on `ShowItemTooltip`, and `SearchAH` does nothing while the AH is closed. The Portfolio tab's Details and Min chance moved to the snapshot line (plan C1).
- 2026-12-05: Sudden movers in the addon AM4: documents. The batch is built (AM1–AM4); the movers mockup records how the game differs (plan C1–C8). No component changes.
- 2026-12-05: The Blizzard feed is the default (SRC21): `[cloud] intel_url` defaults to the user's distribution and `forever.normal.horde.us` with no `[sources]` table defaults to the blizzard source, so friends' installs on that market read the published summary instead of AHledger. No component changes; `intel_url = ""` turns it off.
- 2026-12-06: Packed hourly history built (`docs/plans/packed-hourly-history.md`, PH1–PH5): `candles_h1` and `sales_h1` become `candles_h1d` and `sales_h1d`, one row per item and UTC day (`history/hourly_codec.py`, `history/hourly_store.py`, `history/hourly_sql.py`; schema 38, migrated in place); the old names stay as TEMP views on every connection. The cloud's 45-day rollup into `candles_d1` is retired: hourly rows are kept 90 days everywhere, and the cloud history levels off near 3.2 GB. No component or flow changes.
- 2026-12-10: Equipped gear: the addon's `Capture/Equipment.lua` writes the `equipment` field (each character's worn items, slot, key and item level), ingested into `equipment` (schema 39), newest snapshot whole. Only the AI assistant's `query` tool reads it, so the user can look up upgrades; it is not stock, and no page, plan or addon file uses it.
