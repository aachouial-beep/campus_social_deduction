# Campus Fest — PED Progress Checklist (Live Source of Truth)

> **Last Updated:** 2026-12-31 19:22 (UTC+1)  
> **Active Branch:** `map-cleanup-core-zones`  
> **Test Suite Status:** `.\venv\Scripts\python.exe -m pytest -q` → **`45 passed in 93.20s`**  
> **Active Map Zones:** `11` core `.tmx` zones (`28` tasks `T1`–`T28` mapped to `MiniGame` subclasses via `shared/task_catalog.py`, `4` sabotages `S1`–`S4` with exact timers `60s/45s/60s/60s`, repair minigames & live Pygame VFX).  
> **Rule:** Update this file automatically after every completed task, bug fix, merge, or test run.

### Legend
- `[x]` Done & verified in code (file path + brief proof).
- `[~]` Partial / placeholder / stub (explains what is missing).
- `[ ]` Not started yet.

---

## 1. Chouial Ahmed Amine (Logic, Maps & Server Rules)

### Phase 1 (J1–J5)
- [x] `shared/constants.py` — `TICK_RATE=30`, `DT=1/30`, `PLAYER_SPEED=200.0`, `PLAYER_HITBOX_SIZE=(28, 28)`, `FOV_RADIUS_NORMAL`/`BLACKOUT`, `KILL_RANGE`, `REPORT_RANGE`, `KILL_COOLDOWN`, `CRITICAL_SABOTAGE_DURATION=45.0`, `PHOTOGRAPHER_FLASH_DURATION=2.0`, `PHOTOGRAPHER_FLASH_COOLDOWN=30.0`, `GOSSIP_FAKE_ALERT_QUOTA=2`, `COOP_TASK_TIMEOUT=15.0`, `MIN_PLAYERS_FOR_INSPECTOR=6`, `Faction`, `Role` (6 official PED IDs), `GamePhase`, `ROLE_FACTION_MAP`.
- [x] Headless XML map parser — `server/map_loader.py` (`WorldMap`, `ZoneData`, `Rect`, `Polygon`, `Portal`, `SpawnPoint`, `TaskZone`, `OcclusionShape`) using only `xml.etree.ElementTree`, zero `pygame`/socket deps.
- [x] AABB/polygon collision & `is_ghost` sliding — `server/physics.py` (axis-separated X/Y AABB, ear-clipping + SAT MTV for polygons, sub-stepping, ghost wall bypass with strict zone boundary clamp).
- [x] `exterior` zone removed — `assets/maps/zones/exterior.tmx` and `assets/maps/images/full_map.png` deleted; default zone switched to `entrance_hall` (`spawn_main`). *(Legacy `assets/maps/campus.tmx` still exists as unused fallback.)*
- [x] Core map pruning (`map-cleanup-core-zones`) — deleted the 27 outer wing `.tmx` zones (NE/NW computer labs, SE/SW TD & amphi wings) and 7 exclusively-used PNGs; pruned dangling portals/spawns from `back_corridor_building.tmx` and recentered `client/campus_map_overlay.py` on the `11` surviving core zones (`11/11` reachable from `entrance_hall`).
- [~] Tiled `.tmx` maps (`portals`, `spawns`, `tasks`, `collisions`, `occlusion`) — all 11 core zones parse cleanly with 0 broken portals and 0 spawn/wall/portal overlaps; all 11 include `<objectgroup name="occlusion"/>`. **Missing:** manual drawing of interior `occlusion` shapes in Tiled and final visual verification of room furniture/task props.
- [x] Unit tests — `tests/test_map_and_physics.py`, `tests/test_game_state.py`, `tests/test_social_deduction.py`, `tests/test_tasks.py`, `tests/test_roles_and_sabotage.py`, `tests/test_occlusion.py`, `tests/test_security_and_edges.py`, `tests/test_network_smoke.py` (`35` passing tests).

### Phase 2 (J6–J10)
- [x] `server/game_state.py` core dataclasses & state machine — `PlayerState`, `TaskState`, `BodyState`, `SabotageState`, `GameState` with `LOBBY` → `PLAYING` → `MEETING` → `GAME_OVER`.
- [x] 6 roles & 6-player Inspector rule — `assign_roles()` in `server/game_state.py` (`organisateur`, `president_club`, `photographe`, `saboteur`, `colporteur`, `inspecteur`); `inspecteur` excluded for `< 6` players and included at `>= 6`.
- [x] Task progression & ghost tasks — `assign_tasks()`, `complete_task()` (proximity-checked for living players, allowed anywhere for ghosts, prevents double-completion), `get_task_progress()`, `get_task_progress_ratio()`.
- [x] 45s sabotage countdown & repair — `trigger_sabotage()` (records `zone_id`, `x`, `y`), `tick_sabotage(dt)` (wired into `update(dt)`), `repair_sabotage(player_id)` (`blackout`, `fire_alarm`, `stolen_permit`).
- [x] Anti-wallhack filtering — `get_snapshot_for_player()` / `get_state_for_player()` in `server/game_state.py` hides ghosts from living players, hides Saboteur identities from  crew/neutral until ejection or `GAME_OVER`, filters `bodies` to viewer's `zone_id`, and returns only viewer's own `tasks`.
- [x] 4 win conditions — `check_win_condition()` + `resolve_votes()` + `tick_sabotage()` cover: crew (all tasks done OR 0 Saboteurs alive), impostor (Saboteurs ≥ non-Saboteurs OR sabotage timer = 0), and neutral (`inspecteur` ejected after first free emergency).
- [x] `server/combat_voting.py` — `compute_vote_tally()` (`president_club` weight = 2, tie/skip handling), `use_photographer_flash()` (30s cooldown, 2s `flashed_timer`, cone check), `use_gossip_fake_alert()` (2-alert quota).
- [x] Action wiring — `server/logic_interface.py` (`GameStateLogic`) connects `KILL_ATTEMPT`, `REPORT_BODY`, `EMERGENCY_MEETING`, `CAST_VOTE`, `COMPLETE_TASK`, `USE_ABILITY` (`flash`, `fake_alert`, `ghost_teleport`), `TRIGGER_SABOTAGE`, `REPAIR_SABOTAGE`, `CHAT_MSG`.

### Phase 3 (J11–J15)
- [x] **Delta-Encoding** helper — `GameState.get_delta_for_player(player_id, last_snapshot)` in `server/game_state.py` returns `full=True` initially and only changed `players`, `removed_player_ids`, and changed top-level fields afterward (ready for network layer to consume).
- [x] Strict malformed payload rejection — `shared/protocol.py` (`validate_client_message`) + `server/logic_interface.py` (`USE_ABILITY` validates `ability`, `dx`, `dy`, `kind`, `zone_id`; rejects `bool`/`NaN`/`inf`/non-strings safely).
- [x] Sabotage repair proximity & ghost ban — `repair_sabotage()` in `server/game_state.py` enforces same `zone_id`, `REPORT_RANGE` (`80.0` px), and `is_alive=True`.
- [x] Strict ghost action bans & ghost chat mute — ghosts cannot kill, report, call meetings, vote, or repair sabotage in `server/game_state.py`; `server/logic_interface.py` routes ghost `CHAT_MSG` **only to other ghosts**.
- [x] Edge-case security tests — `tests/test_security_and_edges.py` covers ghost chat mute, malformed `USE_ABILITY` payloads, sabotage repair proximity + ghost ban, and delta-encoding.
- [~] **Anti-Speedhack** validation — `server/main_server.py` enforces `MOVE_CREDIT_CAP = 8` and `game_state.move_player()` normalizes `hypot(dx, dy) > 1`; **missing:** server-side timestamp/delta audit tests.
- [~] Final balance tuning & Phase 3 minigame/sabotage catalog — base constants finalized in `shared/constants.py`; **missing:** dedicated server-side catalog mapping minigame IDs to zone tasks.

---

## 2. Hafdi Akram (2D Rendering, Raycasting & UX)

### Phase 1 (J1–J5)
- [x] `client/renderer.py` — 60 FPS loop in `client/main_client.py`, smooth camera offset, 7-character spritesheet loader (`yacine`, `skert7`, `l3arbi`, `hmida`, `akram`, `adem`, `islem`), multi-zone `WorldMap` integration via `set_zone(zone_id)`.
- [x] 2.5D Y-sorting / occlusion integration — `client/occlusion.py` (`build_occlusion_sprites` + `draw_occlusions_for_player`) wired into `client/renderer.py` (`draw_world`) and `debug_walk.py` (`O` toggle).
- [x] `client/fov_raycast.py` — `FOVRaycaster` converts wall rects to segments, computes 360° + corner visibility polygon, draws fog of war with blackout radius reduction (`0.42x`). *(Note: does not yet raycast `collision_polygons`.)*
- [x] `client/minigames.py` — `AudioMixerMinigame` and `TicketPrinterMinigame` implemented.

### Phase 2 (J6–J10)
- [x] `client/ui_voting.py` — meeting screen, live chat input + quick phrases, ghost input/vote block (`if local_is_ghost: return`), player voting grid + Skip button, expulsion animation.
- [x] Role visuals — Photographe flash cone + reveal tags (`draw_photographer_flash` in `client/renderer.py`), Colporteur/system phone alerts in HUD (`draw_hud`).
- [x] Dynamic sabotage effects — reduced FOV blackout (`FOVRaycaster.draw_fog`), 45s red countdown banner, directional repair arrow (`draw_hud`).
- [~] Progressive stage lights tied to task progress — `_draw_festival_stage()` exists in `client/renderer.py` (lights at 25/50/75/100%), but is currently **only drawn in fallback mode** (`if self.world_map is None:`).
- [x] 15s co-op task bar — progress bar + Cancel button rendered in `client/renderer.py` (`draw_hud`).
- [x] Interactive Campus Map Overlay — `client/campus_map_overlay.py` toggled with `TAB`, corner HUD badge, portal lines, task markers, ghost click-to-teleport wired in `client/main_client.py`.
- [x] Online action keybinds & HUD hint bar — `client/main_client.py` wires `K`/`Space` → `KILL_ATTEMPT`, `R` → `REPORT_BODY`, `E` → `REPAIR_SABOTAGE`/`EMERGENCY_MEETING` with bottom shortcut bar.

### Phase 3 (J11–J15)
- [x] `client/main_client.py` state machine — `MENU` → `LOBBY` (ready toggle & color picker) → `ROLE_REVEAL` → `PLAYING` → `MEETING` → `GAME_OVER` (+ Replay / Return to Menu).
- [x] Phase 3 minigame UIs — `ProjectorMinigame` and `WiringMinigame` implemented in `client/minigames.py` (bound to keys `1`–`4`).
- [~] `assets/audio/` (`pygame.mixer` SFX) — `SoundManager` in `client/main_client.py` is wired to play `step`, `task_ok`, `sabotage`, `report`, `flash`, `kill`, but **`assets/audio/` contains only `.gitkeep` (no `.wav`/`.ogg` files yet)**.
- [x] Ping HUD indicator — color-coded RTT display (`<80ms` green, `<160ms` amber, `>=160ms` red) in `client/renderer.py` (`draw_hud`).
- [ ] QA under simulated latency/packet loss — not started.

---

## 3. Hemici Adem (Network, Sync & DevOps)

### Phase 1 (J1–J5)
- [x] `shared/protocol.py` — framing, `PROTOCOL_VERSION=1`, `MAX_MESSAGE_SIZE=64KB`, `CLIENT_SCHEMAS`, `validate_client_message`, `seq`/`timestamp` on `MOVE`, `json` and `msgpack` encode/decode.
- [ ] `docs/protocole_reseau.md` — **missing** (`docs/` contains only `.gitkeep`).
- [x] `server/network_handler.py` — async WebSocket server (`websockets`), handshake (`HELLO`/`WELCOME`), lobby lifecycle, per-client writer task, outbox limit, strike system, heartbeat timeout check.
- [x] `client/client_network.py` — threaded `asyncio` + thread-safe `incoming_queue`/`outgoing_queue`, **wired** to the `Connexion Serveur (Réseau)` button in `client/main_client.py`.
- [x] Multi-client smoke test — `tests/test_network_smoke.py` tests 2 clients (`Alice` & `Bob`) end-to-end (`HELLO`/`WELCOME`, `START_GAME`, `MOVE`/`STATE_UPDATE`, `CHAT_MSG`).

### Phase 2 (J6–J10)
- [x] `server/main_server.py` — 30 Hz fixed tick loop with `MOVE_CREDIT_CAP`, wired to `GameStateLogic` (`server/logic_interface.py`).
- [x] Client-side prediction & reconciliation — `Predictor` in `client/client_network.py` (`predict`, `reconcile`, smooth residual `offset`).
- [x] Remote player interpolation — `Interpolator` in `client/client_network.py` (`interpolation_delay=0.06` = 60 ms).
- [~] Co-op task sync (15s timeout) — `server/main_server.py` & `server/network_handler.py` call `CoopCoordinator`, **but `server/coop.py` is currently a local-only no-op stub**. Real co-op coordination is still missing.
- [x] `PING`/`PONG` heartbeat & RTT measurement — implemented in both `server/network_handler.py` (`check_timeouts`) and `client/client_network.py` (`ping_ms`).

### Phase 3 (J11–J15)
- [x] `msgpack` support in `shared/protocol.py` — default `wire_format="msgpack"` in `ClientNetwork` and `encode`/`decode` in `shared/protocol.py`.
- [~] `common/logger.py` & `common/config.py` — **local-only temporary stubs** currently exist (untracked in git); real `common/` package from Adem has not been pushed yet.
- [ ] `config.json` — **missing** at repo root.
- [x] `.gitignore` — standard Python/venv/PyInstaller/pytest ignore rules present.
- [ ] `tests/test_network_integration.py` — **missing** (only `tests/test_network_smoke.py` exists).
- [x] `requirements.txt` — lists `pygame-ce`, `pytmx`, `websockets`, `msgpack`, `pytest`.
- [~] `README.md` — contains only `# campus_social_deduction` (needs setup/run instructions).
- [ ] PyInstaller executables — not started.

---

## Top 5 Immediate Next Actions (Priority Order)

1. **Replace local stubs (`server/coop.py`, `common/config.py`, `common/logger.py`) + add `config.json`** — merge Adem's real `common/` package and `CoopCoordinator` implementation so co-op tasks (15s timeout) and server config work for the whole team without untracked stubs.
2. **Run a live 2+ player LAN/localhost playtest** — launch `server.main_server` + 2 instances of `client.main_client` to verify lobby → role reveal → zone portals → `K`/`R`/`E` actions → meeting/vote → game over end-to-end.
3. **Wire `get_delta_for_player()` in `server/main_server.py` (with Adem)** — switch tick broadcasts from full snapshots to delta-encoded updates once client delta-patching is ready.
4. **Draw remaining `occlusion` shapes & add `assets/audio/` SFX** — populate the empty `<objectgroup name="occlusion"/>` layers in Tiled on key rooms for full 2.5D depth sorting, and add `.wav`/`.ogg` files to `assets/audio/`.
5. **Write `docs/protocole_reseau.md`, `README.md`, and clean stray root files** — document the final `shared/constants.py` + `shared/protocol.py` contract, remove unused stray root files (`logic_interface`, `test_yacine.py`, `yacine_sprite.py`, `logs/`), and prepare PyInstaller packaging.
