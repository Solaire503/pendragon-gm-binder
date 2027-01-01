# Pendragon GM's Binder

A web-based campaign management tool for a Pendragon 6th Edition tabletop RPG. Single GM (Steve), 4 active players, hosted on Ubuntu Server via Proxmox.

## Tech Stack

- **Backend:** Python 3.12, Flask 3.1.0, single-file `server.py`
- **Frontend:** Vanilla JS (no frameworks, no build step), single `index.html` entry point
- **Storage:** JSON files on disk — no database
- **CSS:** Single `css/style.css`
- **Auth:** Werkzeug bcrypt, session-based, roles: GM / Player / Observer
- **Dependencies:** `requirements.txt` — Flask, Werkzeug, bcrypt and anthropic

## Running Locally

```bash
cd /home/solaire503/pendragon
source .venv/bin/activate
python3 server.py
# Runs on http://localhost:8765
```

Production runs as `pendragon.service` (systemd). Restart: `sudo systemctl restart pendragon.service`

## Project Layout

```
pendragon/
  server.py                  Flask backend (all routes, auth, file I/O)
  index.html                 SPA entry point
  sw.js                      Service worker (offline fallback, cache v53)
  config.json                Save file path config
  requirements.txt           Python deps
  css/style.css              All styles
  js/
    save-merge.js            Three-way GM save merge and conflict choices
    store.js                 Client state, revision checks and player refresh
    tidings.js               Dashboard tales drawn from existing records
    components.js            Shared UI (Modal, CardPopup, API helper, esc())
    app.js                   App init, tab switching, polling bootstrap
    at-mention.js            @mention autocomplete in text fields
    statblock-templates.js   NPC stat block rendering
    multiplayer.js           Heartbeat, presence, broadcast polling
    pins.js                  Persons of Interest (pinned NPCs)
    event-staging.js         Event staging list (GM-only, localStorage)
    tasks.js                 Tasks & Reminders widget
    notifications.js         Notification bell + dropdown
    notes.js                 Player notes (general, manor, impressions)
    comments.js              NPC comment threads
    data/
      seed-npcs.js           Default NPC data
      seed-manors.js         Default manor data
      patch-notes.js         FEATURES + PATCH_NOTES arrays
    tabs/
      dashboard.js           Player/GM dashboard
      roster.js              NPC roster grid
      manors.js              Manor management
      families.js            Family/household view
      tree.js                Canvas-based family tree
      winter.js              Winter phase mechanics
      solos.js               Solo adventures
      mausoleum.js           Dead knight archive
      chronicle.js           Year-by-year campaign chronicle
      journal.js             Player journal
  player_data/{username}/    Per-player: horses.json, pins.json, notes.json, notifications.json, tasks.json
  battle-state.json          Active battle and archive
  scripts/backup-binder.sh   Nightly wrapper installed in the account home
  scripts/backup_binder.py   Build and verify a home-relative archive
  backups/                   Rolling last-5 saves and private recovery snapshots
  planning/                  Design docs (gitignored)
```

## Script Load Order (matters)

Use `index.html` as the source of truth. Load `save-merge.js` before `store.js`, `tidings.js` before the dashboard and `app.js` last. Only the GM receives the two seed scripts.

## Key Globals

- `APP` — main app object (all caps)
- `STORE` — client data store, loaded from server on init
- `window.esc()` — HTML escape helper, use on ALL untrusted data in innerHTML
- `isGM()` / `isObserver()` — role check helpers (components.js)
- `hhColour()` / `roleColour()` — household/role color helpers (components.js)
- `API.get/post/put/patch/del` — fetch wrapper returning `{ok, data, status, error}` (components.js)
- `Components` — shared UI factory (Modal, CardPopup, NPC cards, confirm dialogs)
- `EventStaging` — GM-only event staging list (localStorage, event-staging.js). Guard with `typeof EventStaging !== 'undefined'`
- `PinsManager` — Persons of Interest pin system (server-side, pins.js). Guard with `typeof PinsManager !== 'undefined'`

## Server Helpers

- `_read_json(path)` / `_write_json(path, data)` — use instead of raw json.loads/Path.read_text
- `_atomic_write(path, content)` — safe file writes with temp + rename
- `_player_campaign` and `_player_npc` control player and observer visibility. Keep the NPC PATCH response scoped too. The README documents the role matrix.
- `_safe_npc` shapes bot and MCP replies. Public notes remain visible. GM notes require GM access.
- `_serialize_comment(c, is_gm)` — always use when returning comment data from any endpoint
- `_csrf_check()` — call on all state-changing routes

## Auth Decorators

- `@login_required` — any authenticated user
- `@gm_required` — GM role only
- `@bot_required` — Caliburn bot Bearer token auth
- `@mcp_required` / `_auth_gm_or_mcp()` / `_auth_gm_or_mcp_read()` — MCP bridge Bearer token (`MCP_KEY`) or GM session

## MCP Bridge

- `mcp_server.py` (FastMCP, own venv `mcp-venv/`) wraps the `/api/mcp/*`, `/api/arcs`, `/api/prep` routes as Claude tools. stdio for Claude Code, `--http` on port 8766 behind Cloudflare (`pendragon-mcp.service`). Restart it after adding tools.
- Tools cover NPCs, relationships, life events, chronicles, arcs, session prep, and (v3.15.0) the player manors: `list_manors`, `get_manor`, `get_manor_year`, `get_manor_reference`, `record_manor_year` (dry-run by default), `update_manor_year`, `delete_manor_year`, `update_manor`, `add/update_manor_damage`, `add/update_manor_improvement`.
- NPC/vassal manors (v3.17.0) live in `binder['npcManors']` (the NPC Manors tab, `js/tabs/npc-manors.js`), NOT in `manors`. MCP tools: `list_npc_manors`, `get_npc_manor`, `create_npc_manor`, `update_npc_manor` (silent field edit), `assign_npc_manor` (grant/inherit/abdication/escheat/assume — writes the Chronicle line and runs `_sync_vassal_knight`, the server mirror of `STORE.syncVassalKnight`). Keep the server routes in step with `TabNpcManors._saveAssign/_saveSuccession/_saveTrustAssign`. `_find_manor` misses now return a 404 that names the NPC-manor tools when the name is in the registry.
- NPC Glory via MCP: the Claude.ai client sends `int | str` arguments as text, so `/api/mcp/npc` routes run `_coerce_npc_glory` ("1500" → 1500, "veteran" → Veteran) before `_valid_npc_glory`. `update_npc(glory_add=N)` adjusts an exact score (refused for categories/N/A).
- `record_manor_year` is the server-side mirror of `TabManors._saveHistoryInline` — keep the two in step when the form's maths changes (`_build_year_entry` in server.py).
- `manor-ref.json` is GENERATED from `js/data/manor-tables.js` by `node scripts/gen-manor-ref.cjs`; rerun it after editing the tables. Served via `/api/mcp/manor-reference`.
- Winter Phase + solo tools (v3.16.0): `winter_overview`, `roll_survival`, `roll_childbirth`, `roll_marriage`, `roll_marriage_rank`, `roll_solo_event` are ADVISORY — they run `scripts/roll-bridge.cjs`, which evaluates `js/tabs/winter.js` + `js/tabs/solos.js` headlessly in node (the real tables, nothing re-typed) and write nothing. Only `confirm_death`, `record_birth`, `resolve_birth_tragedy`, `confirm_marriage`, `marriage_wait`, `add_life_event` write, and only after Steve confirms — he may reroll or overrule any roll. If a winter/solo method starts touching the DOM, the bridge's stubs in roll-bridge.cjs need extending.
- Dice rule: Steve rolls every MANOR die by hand (no rolling in manor tools). Winter and solo tables roll in-app, so the bridge may roll there.
- `get_npc` returns the full stored card (`_safe_npc(full=True)`); `search_npcs` and bot endpoints keep the slim whitelist.
- Discord tools (v3.18.0) live in `discord_tools.py` and are attached by `discord_tools.register(mcp, SECRETS)` in mcp_server.py: `discord_list_channels`, `discord_read_messages`, `discord_post_announcement`, `discord_create_poll` (style native|embed), `discord_poll_results`, `discord_close_poll`, `discord_post_session_muster`, `discord_event_rsvps`, `discord_edit_message`, `discord_delete_message`. They call Discord's REST API directly with Caliburn's token (`DISCORD_*` keys in secrets.env), so posts appear as Caliburn and need no Anthropic API. Writes default to `dry_run=True`; reading AND posting are limited to channels under `DISCORD_WRITE_CATEGORY` ("The Round Table") plus `DISCORD_ALLOWED_CHANNELS` ids — Steve's privacy call, do not loosen without asking. The "Caliburn Poll" / "Caliburn Muster" embeds are kept live by the reaction handler in caliburn-bot/caliburn.py (`_refresh_poll_embed`, `_refresh_muster_embed`) — the footer text is the contract between the two (`Caliburn Poll · single|multi · ends <iso>Z`, `CLOSED` freezes it), and the bar renderers are duplicated in both files on purpose. Tests: `mcp-venv/bin/python -m unittest tests.test_discord_tools` (httpx MockTransport; skipped under .venv).

## Data Model

- **Main save:** `config.json` selects the campaign via `saveFile` (currently `binder-save.json`) — NPCs in `living` (list) and `dead` (list), NOT an `npcs` dict
- **Chronicle:** `STORE.chronicle` is singular; values are flat arrays, not objects with `.events`
- **NPC Glory:** `glory` is a nonnegative integer (including zero), `"N/A"`, or a category name: Non-knight, Unproven, Veteran, Respected, Notable, Renowned, Illustrious, Extraordinary, Legendary. Use `npcGloryText(npc)` for display and `npcGloryMode(npc.glory)` before arithmetic. Categories never imply an exact score. Battle awards remain numeric.
- **NPC fields:** `pronoun` (singular), `year_born` (not birth_year)
- **IDs:** Chronicle/solo IDs use `crypto.randomUUID()`, not `Date.now()`. Vassal IDs use `Date.now() + random suffix`
- **Manor DV:** Total DV = `m.dvBase` (manual) + sum of `improvement.dvMod` — not a single stored field
- **Manor Treasury:** Comes from latest history entry (`m.history[last].treasury`), NOT a direct field on the manor
- **NPC Training fields:** `page_type` (Page/Oblate/Druidic Initiate), `page_placed` (flag), `page_court` (location), `training_path` (Squire/Steward/Clergy/Druid), `training_where`/`training_npc_id`, `came_of_age` (flag)
- **Training path locks:** Oblate → Clergy only, Druidic Initiate → Druid only, Page → Squire/Steward/Clergy
- **Record Year persistence:** In-progress recording saved to `localStorage('pendragon_record_year')` with `_recordingKey` tracking which manor is recording
- **Players poll** `/api/player-load`; **GM polls** `/api/load` — never merge these
- `/setup` is localhost-only

## Critical Rules

- **HTML escaping:** Always use `esc()` on user data in innerHTML
- **onclick attributes:** NEVER use `JSON.stringify(stringVar)` inside `onclick="..."` — double quotes conflict with HTML attribute quotes. Use template literal with single quotes: `'${varName}'`
- **GM-only UI:** Add `.gm-only` class (has `display: none !important` for non-GM)
- **CardPopup vs Modal:** `Components.openNpcCardPopup(id)` always opens CardPopup (stacks on Modal). `Components.openNpcCard(id)` opens CardPopup if one is open, otherwise Modal
- **NPC delete cascade:** Client calls `STORE.deleteNpc(id)` then `API.post('/api/npc/<id>/purge')` — purge cleans server-side orphans
- **`addRelationship()` returns null on rejection** — callers should handle null
- **CSRF:** Every state-changing endpoint must call `_csrf_check()`
- **Versions:** `APP_VERSION` in server.py — bump on releases, keep SW cache name in sync

## CSS Conventions

- CSS custom properties for z-index scale: `--z-pocket` through `--z-popover`
- Medieval palette tokens: `--parchment`, `--oak`, `--verdigris-*`, `--crimson-*`, `--gold-*`
- Mobile breakpoint: 640px
- `@media (hover: none)` for touch-specific overrides

## Git / Deploy

- **Branch:** main
- **Remote:** https://github.com/Solaire503/pendragon-gm-binder (private)
- **Gitignored:** secrets.env, users.json, binder-save.json, player_data/, backups/, planning/, .claude/
- **Deploy:** push to main, then `sudo systemctl restart pendragon.service` on the server
- The 03:00 UTC cron runs `~/backup-binder.sh`. Verify the configured save and uploaded archive before pruning dated backups older than 30 days. See README for restore instructions.
- Run one Binder process per campaign. GM saves require the revision from `/api/load`. Player polling uses a separate account-specific ETag. Never use a player response as a full GM snapshot.
- After a restart, verify the running version through `/api/bot/status`. Refresh existing tabs. Update the release entries in `js/data/patch-notes.js` and check that `/api/bot/patch-notes` reads them.

## Project Tracker (storybloq)

Battle Records work is tracked in storybloq (MCP). At session start, run `storybloq_status` + `storybloq_handover_latest` for current state. When you complete a ticket's work, mark it complete with `storybloq_ticket_update` and leave a handover before ending the session — a stale tracker is worse than none.

The tracker lives in `~/.story`. When the MCP tools are unavailable, run `storybloq status` and `storybloq handover latest` from the account home.

## Testing

Focused regression checks: `node tests/glory.test.cjs` and `.venv/bin/python -m unittest discover -s tests` (Glory, MCP manor API, MCP winter/solo API, life-event chronicle mirror; isolated temporary saves — `tests/test_manors.py` replays real ledger years through the server to prove the maths matches the form; `tests/test_winter.py` needs node for the roll bridge). Verify other changes with:
- `python3 -m py_compile server.py` — syntax check backend
- `node -c <file.js>` — syntax check frontend files
- `curl` against running server for API endpoints
- Run `node --test tests/*.test.cjs` and `mcp-venv/bin/python -m unittest tests.test_mcp_year_died` for the other suites.
- Run `node tests/browser-review.cjs` for isolated Chromium coverage of player refresh, placement and GM save conflicts. See README for browser dependencies. Use invented records for write tests.

## Caliburn Discord Bot

Separate project at `/home/solaire503/caliburn-bot/`. Runs as `caliburn.service`. Talks to the binder via `/api/bot/*` endpoints using a Bearer token. Commands: /roll, /skill, /passion, /oppose, /trait, /damage, /feast, /justice, /speak, /npc, /chronicle, /year, /bugreport, /help. Also hosts the reaction handler that keeps the MCP's Caliburn Poll / Caliburn Muster embeds live (see MCP Bridge above); restart `caliburn.service` after changing it.
