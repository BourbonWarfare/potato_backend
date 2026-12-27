# potato_db

The HTTP backend powering the [Bourbon Warfare](https://bourbonwarfare.com) ARMA group.

It started life as the backend for the BW Mission Database and grew into a general-purpose group server: user/role/group management, mission upload and metadata, ARMA dedicated-server orchestration, a cron runner for scheduled work, and a small realtime event bus that talks back to the Discord bot.

It is the backend half of a pair. The frontend is the Discord bot [potato_bot](https://github.com/bourbonwarfare/potato_bot), which consumes this API over HTTP.

## What it does

- **Auth / users / groups / roles.** Discord OAuth2 login, session tokens, per-role permissions, group membership. Bot-style logins for trusted clients (the Discord bot, the cron runner).
- **Missions.** Upload and version ARMA `.pbo` missions, store metadata, track iterations.
- **ARMA server ops.** Start, stop, restart, update, and mod-update dedicated ARMA servers via `steamcmd` and a PowerShell helper.
- **Cron runner.** Loads `cron_*.py` files from a configurable directory and runs them on a schedule. Reloads on change.
- **Realtime bus.** Internal event queue that lets crons and endpoints push messages to the Discord bot via `/api/v1/realtime`.

Architecture diagrams live in [`arch/`](./arch).

## Technology

- **Python 3.12**, dependencies pinned with [uv](https://docs.astral.sh/uv/).
- **[Quart](https://quart.palletsprojects.com/)** ASGI web framework, served by **[Uvicorn](https://www.uvicorn.org/)** in production.
- **[SQLAlchemy](https://www.sqlalchemy.org/)** + **[pg8000](https://github.com/tlocke/pg8000)** against **PostgreSQL**, with **[Alembic](https://alembic.sqlalchemy.org/)** migrations.
- **[aiohttp](https://docs.aiohttp.org/)** + **aiodns** for outbound HTTP (Discord OAuth, the cron runner's self-calls).
- **[cron-converter](https://pypi.org/project/cron-converter/)** for parsing cron strings.
- **[python-dotenv](https://pypi.org/project/python-dotenv/)** plus a small key-value config loader (`conf.kv`).
- **[pytest](https://pytest.org/)** (+ `pytest-asyncio`, `pytest-mock`, `pytest-cov`) for tests, **[ruff](https://docs.astral.sh/ruff/)** for lint and format, **[ty](https://github.com/astral-sh/ty)** for type checking.

## Surfaces

- REST API mounted under `/api/v1/{auth,user,group,admin,missions,server_ops,realtime}`.
- Loopback-only API under `/api/local/*` for trusted same-host callers.
- HTML routes under `/` for the OAuth callback flow.

## Session history and attendance

Anyone can browse completed sessions under `/sessions/` and see start dates, observed peaks, and recorded mission titles.
Signed-in users can open session details. Played missions link to their mission pages and show starting and final ORBATs,
where available, grouped by side.
History responses omit Steam IDs. Apply the Alembic migration before deploying the history reader and updated mission writer.

Backend consumers can use these authenticated routes (existing session management routes are unchanged):

- `GET /api/v1/session/history?page=1` — newest-first completed sessions with observed peaks and mission titles, and `has_more` for pagination.
- `GET /api/v1/session/history/{session_id}` — session roster and played-mission snapshots.
- `GET /api/v1/session/history/{session_id}/attendance` — the anchor session's observed peak and rolling 4- and 8-session
  averages in `attendance.overall`, `attendance.coop`, and `attendance.tvt`. Use the session ID from the mission-end event;
  `finished: false` means the result is provisional and can change as more missions finish.

Each average uses one observed peak per session, not an average across missions or a sum of different rosters. Older
in-progress sessions are excluded. The overall window uses consecutive finished predecessors; a missing observation leaves
that window unavailable (`null`). Category windows use sessions with a recorded mission of that category and are only
reported if the anchor also has that category. A mixed session can contribute to both series. Incomplete windows are `null`.

Mission categories are stored separately from numeric tags. `GET /api/v1/missions/types` lists the current tag and category
(`coop`, `tvt`, or `unclassified`); session history also includes each played mission's category. The migration backfills
recognizable mission type names, not numeric tags. Review types left `unclassified` before using the category averages.
Unclassified missions still contribute to the overall peak.

Peaks are the maximum of the stored start/end snapshots, not a continuously sampled server maximum. Earlier missions have
only starting snapshots. Missions the ingestion API did not record (such as unrecognized or below-cutoff missions) are not
included; use that limitation when interpreting the averages for voting thresholds.

## Pinning Arma mod files

Add a `file_hashes` table to a mod's TOML entry to pin any files by their paths relative to the mod directory:

```toml
[mod.example.file_hashes]
"addons/example.pbo" = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
```

Replace the example digest with the SHA-256 of a trusted copy (`Get-FileHash -Algorithm SHA256` on Windows).
PBOs are hashed as whole files. Missing or changed pinned files fail validation. If `file_hashes` is present, every
loose DLL also needs a pin and the mod still needs `allow_dll = true` to use DLLs. Omitting the table preserves the
existing `allow_dll` behavior. Set new pins before updating a mod whose approved files have changed.

From the server checkout, use the mod's TOML key and the file's path inside the mod to print its current digest:

```sh
uv run python manage.py mod-hash example addons/example.pbo
```

This prints only the SHA-256; it doesn't change pins or contact Steam or the database. Use `--config path/to/mods.toml`
if you don't want to use the server's configured mods file. Verify the source before trusting a new digest.

## Building and running

See [BUILDING.md](./BUILDING.md) for local setup, tests, migrations, cron, and the production runbook.

## License

See [LICENSE](./LICENSE).
