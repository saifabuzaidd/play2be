# Play2Be Project Memory — Safe Handoff

**Prepared:** 2026-11-22 20:44 (+02:00)
**Workspace:** `C:\1OTHER\GODOT\Dev_Play2Be`
**Purpose:** Stabilization and handoff only. Do not restart completed work or resume feature implementation outside the explicitly listed unfinished items.

## 1. Chronological Changelog

Dates below reflect available workspace timestamps or conversation context. Where an exact implementation date is unavailable, that uncertainty is stated rather than inferred.

| Date / timestamp | Attribution | Milestone and evidence |
|---|---|---|
| Before 2026-11-20; exact date unavailable | Manus Agent (inherited project baseline) | Existing Play2Be vertical slice established: Godot client, FastAPI backend, teacher dashboard, shared contract files, offline quest fallback, event tracker, and quest/gameplay foundations. This is inherited state, not newly created during the interrupted Phase 1–2 run. |
| 2026-11-21 (source timestamps around 00:15–00:16) | Manus Agent | Zero-trust access-code foundation and focused tests are present in `services/backend-api/app/services/code_service.py` and `services/backend-api/tests/test_code_service.py`; inherited status reports the focused access-code suite passed **9/9**. Crockford Base32 behavior belongs to that work. Re-run focused tests only if specifically authorized; do not infer full E2E coverage from this result. |
| 2026-11-21 and earlier baseline; exact initial date unavailable | Owner decision; Manus Agent implementation retained | Canonical lab session security remains a **six-digit `lab_session_pin`**. The Godot class-join flow already used six digits; the backend contract also uses six digits. The owner explicitly rejected switching lab PINs to four digits. The student PIN remains a separate flow. Align remaining user-facing instructions to six-digit lab PINs. |
| Conversation history; exact date unavailable | Owner decision | v1.0 permitted Egyptian grade levels are exactly `الصف الرابع الابتدائي`, `الصف الخامس الابتدائي`, `الصف السادس الابتدائي`, and `الصف الأول الإعدادي` (Grades 4, 5, 6 Primary and Grade 1 Preparatory). The owner required an extensible active grade catalog, not permanent branching. Do not add other grade options to v1.0. Full enforcement/scaffolding still needs the completion work in Section 3(B). |
| 2026-11-21, approximately 01:47–02:32 (+02:00) | Manus Agent | Platform/admin handoff work updated `services/backend-api/app/api/routes/platform.py`, `services/backend-api/app/services/platform_service.py`, `services/backend-api/app/main.py`, `services/backend-api/app/api/routes/quests.py`, and `apps/teacher-dashboard/index.html`. Inherited handoff `outputs/continuation-verification-handoff.md` records an Arabic role-aware dashboard, expiry-clear admin support, CORS PATCH support, and related continuation work. This is not a verified full school-to-game live HTTP E2E. |
| 2026-11-21 conversation; exact edit time unavailable | Owner decision; existing client retained | Owner made all 14 objective types canonical—not experimental: `DISCOVER_SIGN`, `HARVEST`, `CRAFT_COMBINE`, `PROXIMITY_SETTLE`, `ROUTE_BUILD`, `PLACE_BIOME`, `VOXEL_DIG`, `RATIO_BALANCE`, `PLACE_VOXEL`, `GEOMETRY_BUILD`, `SORT_CLASSIFY`, `SEQUENCE_ORDER`, `FLOW_CONNECT`, `MEASURE_BALANCE`. `packages/contracts/quest_schema.json` already enumerates all 14; handler scripts for all 14 exist. The registry is still static and manifest-driven loading is unfinished. |
| 2026-11-21, approximately 01:36–01:47 (+02:00) | Manus Agent | Existing client UI/HUD/network foundational edits include `apps/godot-client/scripts/ui/start_menu.gd`, `apps/godot-client/scripts/ui/hud.gd`, `apps/godot-client/scripts/ui/class_join_overlay.gd`, `apps/godot-client/scripts/network/network_bridge.gd`, `apps/godot-client/scripts/core/game_manager.gd`, and `apps/godot-client/scenes/levels/main_level.gd`. Menu/HUD UI is largely composed dynamically; do not assume separate production `MainMenu.tscn` or `LoadingScreen.tscn` scenes exist. |
| 2026-11-21, before Phase 1–2 continuation | Manus Agent | Exact Godot 4.7.2 headless editor import completed without missing-resource/script parse errors; it emitted renderer/object cleanup leak warnings at exit. An earlier static integrity verifier passed after allowing built-in `HashingContext`. |
| 2026-11-22 20:43–20:44 (+02:00) | Manus Agent | Stabilization-only continuation: inspected repository timestamps (Git is not available on PATH), ran the requested three fast checks (all exit code 0), checked database sidecars, backups and environment key names, and created this memory file. No Phase 1–2 contract/curriculum/UI implementation files were edited during this stabilization run. |

## 2. Current Architecture State

### (A) Completed & Verified

These statements are limited to files/features with evidence in the current or inherited session; they do not certify full product readiness.

- **Repository shape and shared contracts:**
  - `apps/godot-client/`
  - `apps/teacher-dashboard/`
  - `services/backend-api/`
  - `packages/contracts/quest_schema.json`
  - `packages/contracts/prefab_registry.json`
  - `packages/contracts/landmarks.json`
  - Static integrity verifier recognizes exactly **30 props and 9 voxels** in the canonical prefab registry.
- **Quest/objective baseline:** all 14 objective-handler scripts exist under `apps/godot-client/scripts/quests/handlers/`; the shared quest schema enumerates all 14 objective types. `apps/godot-client/scripts/quests/quest_manager.gd` is described by the inherited audit as reactive/event-driven. **Dynamic handler loading is not complete.**
- **Client compilation check:** on 2026-11-22, `Godot_v4.7.2-stable_win64_console.exe --headless --path apps/godot-client -s res://tests/check_scripts.gd` reported `CHECK_SCRIPTS total=44 failed=0 autoloads=true`, exit code **0**. Shutdown emitted `2 ObjectDB instances were leaked` and `1 resources still in use`; treat those as unresolved warnings, not a clean shutdown.
- **Repository structure verification:** on 2026-11-22, `tools/verify_godot_structure.py` passed with **68 GDScript files, 224 Godot text files, 14 JSON files, 222 UID tokens, 168 UID/import sidecars, 17 class_name symbols, 523 literal res:// references, 30 props, and 9 voxels**. It reported resource paths, sidecars, JSON, canonical registry and static GDScript checks consistent; exit code **0**.
- **Backend syntax compilation:** on 2026-11-22, Python `compileall` for `services/backend-api` completed successfully; exit code **0**. It generated/updated Python bytecode cache files, not application source.
- **Focused backend checks from inherited history:** a focused backend suite passed **12/12**; a separate access-code-focused suite passed **9/9**. A broad `pytest -q` job was stopped by the owner and has no result. Do not restart it without explicit request.
- **Class join contract:** current client and backend preserve the six-digit lab session PIN. Relevant client file: `apps/godot-client/scripts/ui/class_join_overlay.gd`.
- **Dashboard/admin continuation:** see `outputs/continuation-verification-handoff.md` and the modified platform/dashboard paths in the changelog. This does not prove a live full-platform E2E pass.

### (B) Interrupted / In-Progress — Resume Here

**Important stabilization finding:** no source, JSON, or TSCN file was written during the interrupted Phase 1–2 implementation attempt in this continuation. Work stopped during inspection/planning. Recent source timestamps from 2026-11-21 are prior work, not half-written edits from this run. The Phase 1–2 implementation has not been completed. No Git status could be obtained because `git` is not recognized on PATH.

1. **Runtime contract bundle is missing.** Source files are `packages/contracts/prefab_registry.json`, `packages/contracts/landmarks.json`, and `packages/contracts/quest_schema.json`. Still create/synchronize the required runtime copies under `apps/godot-client/data/contracts/`, plus `telemetry_schema.json` and `capabilities_manifest.json`. Keep package contracts as source of truth, preserve the exact 30-prop/9-voxel registry and all 14 objective types, and ensure export inclusion.
2. **Objective/plugin loading still uses hardcoded lists.** Refactor `apps/godot-client/scripts/quests/handlers/objective_handler_registry.gd` to safe manifest-driven loading. `apps/godot-client/scripts/quests/quest_parser.gd` must consume supported types/contract paths dynamically and stop pointing at the old landmarks location. Capability metadata must include the handler identifiers, exact required payload keys, and Arabic display metadata for all 14 types. Existing handlers live in `apps/godot-client/scripts/quests/handlers/`.
3. **Asset registry consumption is not dynamic yet.** Refactor `apps/godot-client/scripts/core/item_registry.gd` to load the runtime JSON contract instead of hardcoding the prop/voxel whitelist and display names. Ensure world resource resolution uses registry metadata and preserves type safety and normalized IDs.
4. **Grade curriculum scaffolds not created.** Create the four required grade scaffolds under `packages/curriculum/`, exactly: `الصف الرابع الابتدائي`, `الصف الخامس الابتدائي`, `الصف السادس الابتدائي`, `الصف الأول الإعدادي`. Include metadata, the four named subjects required by the approved brief, age-appropriate difficulty/time constraints and canonical asset/landmark mappings. Keep grade activation extensible; do not expand v1.0 grade choices.
5. **DLC/world manifest not created.** Add `worlds/dlc_packs/dlc_manifest.json`; `world_01_pharaonic_island` is active and the other three worlds must be structured as subscription/future DLC. Do not invent unverified entitlement behavior.
6. **Network runtime configuration missing.** Add `apps/godot-client/data/network_config.json` with base URL `http://127.0.0.1:8000`, API version `v1`, timeout `8.0`, and the required telemetry flush interval. Update `apps/godot-client/scripts/network/network_bridge.gd` to load it at startup while preserving the existing `--api=` override and environment behavior.
7. **Typed world interaction event coverage incomplete.** Extend `apps/godot-client/scripts/core/event_bus.gd` and connect actual player/voxel/world interaction sources. Keep world scripts quest-independent; evaluation belongs in quest manager/evaluator. Do not add multiplayer or network gameplay.
8. **UI/runtime acceptance work incomplete.** Existing dynamic menu/HUD code is in `apps/godot-client/scripts/ui/start_menu.gd`, `apps/godot-client/scripts/ui/hud.gd`, `apps/godot-client/scenes/levels/main_level.gd`, and `apps/godot-client/scripts/ui/class_join_overlay.gd`. Inspect before editing. Separate MainMenu/LoadingScreen scene files were not found; determine whether the accepted deliverable is to create scenes or retain dynamic composition. Implement/verify requested production menu, loading feedback with 12+ rotating Egyptian Arabic STEM facts, compact HUD and Escape/mouse-capture state machine; avoid debug/sandbox shortcuts and dead actions. Keep six-digit lab PIN copy/validation aligned.
9. **Manual QA guide missing.** Create `MANUAL_QA_WALKTHROUGH.md` with Arabic and English steps, exact backend/portal/Godot launch commands, the realistic Egyptian school scenario with two teachers, Grade 5 and 6 classrooms, three students and one parent, and the approved lesson text. Do not use synthetic data in the actual existing database.
10. **Further Phase 1–2 verification still needed.** In addition to the three checks recorded above, run `apps/godot-client/tests/test_objective_contracts.gd` and the requested headless scene checks after implementation. The editor import already completed earlier, but rerun only if needed after changes. Record actual output/warnings. Do not claim success before tests run.
11. **Database remains unresolved.** Existing DB has four student rows per the inherited read-only inventory and lacked `schools`, `platform_teachers`, `principals`, and `platform_guardians` tables. No cleanup has been performed. Do not delete or migrate rows as part of this handoff; establish identity/back up and obtain authorization before destructive changes.
12. **Do not run the canceled full HTTP E2E.** No full live school-to-game/super-admin E2E pass exists. The prior full HTTP E2E was canceled; renewed explicit authorization is required before restarting it.

Files inspected during Phase 1–2 planning but **not modified in this stabilization continuation**: `apps/godot-client/scripts/core/item_registry.gd`, `apps/godot-client/scripts/quests/quest_parser.gd`, `apps/godot-client/scripts/quests/handlers/objective_handler_registry.gd`, `apps/godot-client/scripts/core/event_bus.gd`, `apps/godot-client/scripts/network/network_bridge.gd`, `apps/godot-client/scripts/ui/class_join_overlay.gd`, `apps/godot-client/scripts/ui/start_menu.gd`, `apps/godot-client/scripts/ui/hud.gd`, `apps/godot-client/scenes/levels/main_level.gd`, and `apps/godot-client/project.godot`.

### (C) Not Started Yet

- **Phase 2:** bilingual `MANUAL_QA_WALKTHROUGH.md` is not present; remaining objective/curriculum/DLC/network/typed-event/loading/HUD work and its verification are itemized in Section 2(B). The attached full brief should be consulted before deciding exact subject labels, lesson text, telemetry interval and headless-scene expectations.
- **Phase 3:** Modular Backend Routers, PostgreSQL/cloud cutover, and split teacher portal JavaScript into maintainable view/modules. Do not migrate or alter production data without explicit approval and a backup/rollback plan.
- **Phase 4:** 3-Tier Sovereign AI Engine and `ai_usage_ledger`. This is not implemented; do not add LLM API calls to active gameplay. Keep any generation asynchronous/pre-baked with approval and deterministic offline runtime.

## 3. Database & Runtime State

- **SQLite database:** `C:\1OTHER\GODOT\Dev_Play2Be\services\backend-api\data\play2be.db`; observed size **143,360 bytes**, last-write timestamp **2026-11-20 22:46:13** (desktop local time). The inherited read-only inventory reported **4 rows in `students`** and missing tables `schools`, `platform_teachers`, `principals`, `platform_guardians`. These records have not been proven synthetic or eligible for deletion. Database was not modified by the stabilization run.
- **SQLite sidecars:** `play2be.db-shm` observed at 32,768 bytes, timestamp 2026-11-21 02:46:19; `play2be.db-wal` observed at 0 bytes, timestamp 2026-11-21 00:16:31. Their presence is not evidence that the database is clean or backed up. Do not delete sidecars while the service might be using the DB.
- **Backups:** workspace recursive filename search found **no `.bak`, `.backup`, or matching `play2be` database backup file**. Make and verify a proper backup before any database cleanup/migration.
- **Environment:** `services/backend-api/.env` is **absent**. `services/backend-api/.env.example` exists and its assignment keys are exactly `GEMINI_API_KEY` and `GEMINI_MODEL`; values are intentionally not reproduced here. Actual environment-injected secret availability was not inspected.
- **Python:** project interpreter path `C:\1OTHER\GODOT\Dev_Play2Be\.work\tools\python312\python.exe` (Python 3.12 per inherited session context).
- **Godot:** `C:\1OTHER\2SAIF\ENGINEERING SOFTWARES\Godot\Godot_v4.7.2-stable_win64_console.exe` (Godot 4.7.2 stable).
- **Verification recorded 2026-11-22:**
  - `& .work\tools\python312\python.exe -m compileall services/backend-api` — **exit 0**.
  - `& "C:\1OTHER\2SAIF\ENGINEERING SOFTWARES\Godot\Godot_v4.7.2-stable_win64_console.exe" --headless --path apps/godot-client -s res://tests/check_scripts.gd` — **exit 0**, 44 scripts listed, 0 failed, autoloads true; shutdown warnings: 2 leaked ObjectDB instances and 1 resource still in use.
  - `& .work\tools\python312\python.exe tools/verify_godot_structure.py` — **exit 0**, PASS with counts recorded in Section 2(A).
  - A separate read-only DB inventory command in this session had a quoting SyntaxError and produced no new DB table/count result; use the inherited read-only inventory figures above, or repeat a correctly quoted read-only check if needed. Do not write to the DB.

## 4. Resume Instructions for the Next Session

1. Open `C:\1OTHER\GODOT\Dev_Play2Be\PROJECT_MEMORY.md` first. Treat Section 2(A) as preserved completed state and Section 2(B) as the exact resume queue. Do not redo A or overwrite existing work simply to establish context.
2. Read the current project/Phase 1–2 specification and inspect only the Section 2(B) target files before editing. The prior architecture brief conflicted on objective count and lab PIN; the owner resolved those conflicts: **all 14 objective types are canonical** and the **lab PIN stays six digits**.
3. Start with contracts and runtime loader synchronization; preserve the existing 30-prop/9-voxel registry and existing resource UIDs/paths. Then proceed through grade scaffolds, DLC/network config, event wiring and UI/manual QA in the order that minimizes breakage.
4. Keep active gameplay deterministic and offline, with no runtime LLM calls and no multiplayer. Do not substitute mock data for connected functionality or call a partially verified path production-ready.
5. Before any destructive DB action, make and validate a backup, inventory/identify the four existing student rows, and seek explicit authorization for deletion if their origin is uncertain. Do not claim the database contains zero synthetic users until directly verified after authorized cleanup.
6. Run targeted validation after edits: Godot editor import, `tests/check_scripts.gd`, `tests/test_objective_contracts.gd`, requested headless scene checks, and `tools/verify_godot_structure.py`. Capture exact pass counts and warning text. Run focused tests only; the stopped broad pytest run remains without a result.
7. Do not restart the canceled full HTTP E2E unless the owner explicitly renews authorization. Finish the Phase 2 handoff guide and report the remaining Phase 3/4 work without silently expanding scope.

## 2026-11-22 23:20 (+02:00) - Phase 1 & 2 completion log
**Changed**
- Contracts: added `capabilities_manifest.json` (14 modes) and `telemetry_schema.json`; `display_name_ar` on all 39 registry entries; `tools/sync_contracts.py [--check]` syncs the 5 contracts byte-identically into `apps/godot-client/data/contracts/`. Duplicate `data/story/landmarks.json` removed. `export_presets.cfg` already has `*.json`.
- Godot: `ContractLoader`; ItemRegistry/WorldBuilder/QuestParser/ObjectiveHandlerRegistry are contract-driven; handlers renamed `handler_<type>.gd` and loaded via manifest `load()` (no DirAccess in handlers, player, baker); `UIState` autoload = Esc/mouse state machine (LOADING > MENU > TABLET > MODAL > PLAYING); `worlds/world_01_pharaonic_island` + `worlds/dlc_packs/dlc_manifest.json` + `WorldLoader`; `MainMenu.tscn`, `LoadingScreen.tscn` (15 rotating Egyptian-Arabic facts); one-line `data/network_config.json` consumed by NetworkBridge; EventTracker periodic flush; HUD trimmed (measured 14.70% at 1152x648 with a 4-objective quest card).
- `packages/curriculum/`: `curriculum_index.json` + `g4..g7.json` (4 v1.0 grades x 4 subjects; difficulty, time limits, landmark/asset/objective-type mappings validated against contracts by `.work/mk_curriculum.py`). Units arrays are empty scaffolds.
- `MANUAL_QA_WALKTHROUGH.md` (bilingual; uses `PLAY2BE_DATA_DIR` temp dir). Lesson text is a stand-in; original brief was not found.
- `tools/verify_godot_structure.py` extended for the new checks.
**Verified (real output)**
- sync_contracts --check OK; verify_godot_structure PASS (30 props, 9 voxels).
- check_scripts total=49 failed=0; QUEST_PARSER_CONTRACTS passed=8 failed=0; tests/test_phase12_flow.tscn failed=0 (run as scene).
- `--headless --editor --quit`: only a SCRIPT ERROR from third-party addon terrain_3d/double_slider.gd:25 plus known ObjectDB/RID leak warnings.
- play2be.db SHA256 unchanged: C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452.
**Gaps / for Phase 3-4**
- `game_manager.gd` still uses DirAccess to scan the local quest library (not handler loading).
- Backend `contracts.py` ENGINE_OBJECTIVE_TYPES not yet derived from the manifest; curriculum not yet consumed by the backend/AI agents; curriculum not covered by the verifier.
- No human UI play-through; QA walkthrough unexecuted; `tests/e2e_runner.gd` not re-run.
- HUD coverage is a computed bounding-box estimate, not a visual measurement.

## PHASE 3-5 PROGRESS (2026-11-23 00:01) - spec file: C:\Users\سيف\AppData\Roaming\Manus\uploads\lmgyT7AAltQUt3Q6egnLzi\T5d80LKvIesFrD3oprJx9z\1-pasted_content.txt (5 parts)
PART 1 GODOT DONE (NOT yet run through headless checks after edits!):
 - game_manager.gd DirAccess removed (uses data/story/local_quests_index.json + user://quest_library_<id>.json + index)
 - packages/contracts/dlc_manifest.json + audio_manifest.json created, synced (sync_contracts FILES extended; --check OK)
 - audio_manager.gd: _load_actions/reload_custom_audio/play_action/open_custom_audio_folder (still uses DirAccess.make_dir_recursive_absolute + verifier must allow it OR replace with OS/FileAccess) ; hooks in class_join_overlay, start_menu, hud tablet button
 - telemetry_schema.json v2; quest_manager._track enriches fields; GameManager.session_mode
 - WorldLoader.catalog/is_launchable/future_notice/badge; start_menu world bar (_build_world_bar, _refresh_worlds_online -> /api/v1/worlds)
 - Client paths cut to /api/v1/quest/active, /api/v1/student/telemetry, /api/v1/student/login, /api/v1/student/lab-check-in?ticket= ; quest_story_hub.gd still uses /api/students/<uuid>/quests and /api/quests/<id> (must repoint); tests/e2e_runner.gd uses /api/telemetry/recent
 TODO P1: curriculum units g4..g7 (empty), verify_godot_structure extension (curriculum/audio/dlc/export filters/DirAccess), test_phase12_flow additions (world bar, audio fallback+custom wav), run all godot checks
BACKEND FACTS: routes under /api: platform.py (router prefix /platform with _auth_router /auth, _student_router /student, _admin_router /super-admin), quests.py(/quests), school.py(/school,/teachers,/classrooms), telemetry.py(/telemetry,/students). Auth deps in platform.py: current_session, principal_session, school_staff_session, super_admin_session. PLANS dict hardcoded FREE/PRO/MAX in platform_service.py (lines 33-37; used in create_classroom, issue_student_credentials, entitlements, admin_update_school). storage.py = sqlite3 Storage class (_tx,_all,_one,_conn), schema string _SCHEMA; PlatformService uses storage._conn. contracts.py ENGINE_OBJECTIVE_TYPES hardcoded frozenset. config.py Settings (PLAY2BE_DATA_DIR). Seed quests dir app/data/seed_quests (7 files, one is 54-byte stub quest_pyramid_construction_01.json); spec wants services/backend-api/data/seed_quests/ (16 quests)- NOTE data dir has the real play2be.db; seeding at startup only if no quests.
TEST ENV: pytest hangs on test_api.py & test_school.py (TestClient hang) ; test_school_game_contract fails; others pass. pytest-asyncio 1.5.0 installed. httpx.AsyncClient+ASGITransport+lifespan_context works (probe OK). Run tests per-file with job timeout.
PART 2-4 NOT STARTED (db.py adapter, plans tables, /api/v1 routers, ai-agents layers, 16 seed quests, portal modules, Dockerfile/compose).

## SPRINT A CHECKPOINT (2026-11-23 00:32) - spec file C:\Users\سيف\AppData\Roaming\Manus\uploads\lmgyT7AAltQUt3Q6egnLzi\LW3vJzLvCzU9Ey6s32W5Ve\1-pasted_content_2.txt (Sprint A only: Task1 client/curriculum, Task2 db+plans+/api/v1, Task3 pytest fix)
TASK 1 DONE+VERIFIED: curriculum units populated (48 units, all 14 types allowed per grade), verifier extended (sprint_a_checks: units, audio 10, dlc 1+3, export *.json, DirAccess only user://), quest_story_hub/e2e_runner repointed to /api/v1/student/quests[/<id>] and /api/v1/telemetry/recent, audio_manager DirAccess scoped to user://custom_audio, test_phase12_flow extended (world bar + audio override) -> PHASE12_FLOW failed=0, verify PASS, check_scripts 49/0 (before the last edits; re-run all godot gates at end).
TASK 2 DONE SO FAR: app/core/db.py (parse_database_url, translate_sql, ConnectionFactory, AdaptedConnection, table_columns, integrity_errors); Storage now uses factory (Storage(db_path) or DATABASE_URL); platform_service no longer has PLANS: DB plans via app/services/config_store.py (ensure_config seeds subscription_plans FREE_TRIAL/SCHOOL_BASIC/SCHOOL_PRO/ENTERPRISE, curriculum_rules(16), world_catalog(4), ai_provider_config, ai_model_pricing, global_ai_mode, ai_usage_ledger + indexes; list_plans,get_plan,update_plan,list_worlds,set_world_status,curriculum_rules,enforce_curriculum(quest,grade_id),get/set_ai_mode); seed files app/data/seed_config/{subscription_plans,ai_providers}.json; atomic quota checks (classroom, student, lab concurrency, AI credit consume/release) in platform_service; legacy plan names map FREE->FREE_TRIAL etc. Boot test on temp dir OK (4 plans, 16 rules, 4 worlds, idempotent).
TODO Task2: contracts.py ENGINE_OBJECTIVE_TYPES from manifest; quests.school_id/owner column (tenant isolation) in storage.upsert_quest/list/get; app/api/v1/ routers (auth, school, quest, telemetry, student, super-admin + /api/version,/api/v1/plans,/worlds,/client-download) in main.py; legacy /api/{quests,school,teachers,classrooms,students,telemetry,platform} removed/locked; Dockerfile + docker-compose.yml; requirements add pytest-asyncio; .env.example has a REAL-looking GEMINI key (AQ.Ab8RN6...) -> replace with blank placeholder!
TODO Task3: conftest async httpx ASGITransport, pyproject asyncio_mode=auto, update test_api/test_school/test_school_game_contract, new tests (db translation, plans/quota, worlds/plans, legacy 401, tenant isolation, brute force, enforce_curriculum); run per-file with timeouts; db hash must stay C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452.
NOTES: embedded python ignores PYTHONPATH -> scripts must sys.path.insert(0,"services/backend-api"). Route inventory in .work/routes.txt, dumps in .work/dump*.txt. Existing platform.py router has all auth/school/student/admin logic (functions reusable: import its handlers/deps; simplest v1 = new module app/api/v1/*.py that reuse platform.py functions + new guarded quest/telemetry routes).

## SPRINT A CHECKPOINT 2 (2026-11-23 01:00)
DONE since checkpoint 1 (all verified by ASGI smoke test: /api/version,/api/v1/plans,/worlds,/client-download=200; legacy /api/quests,/api/students=404; /api/v1/quest,/telemetry/recent=401; admin login=200):
- contracts.py ENGINE_OBJECTIVE_TYPES now derived from capabilities_manifest.json (14 types).
- quest_service: _check_curriculum -> config_store.enforce_curriculum before validate_quest in generate/import/edit/from-template; school_id threaded through. storage: quests.school_id column + migration, list_quests(school_id=), recent_events_for_school().
- platform.py: prefix "/platform" removed; plan patterns accept DB plan ids; login throttling (_login_throttle/_login_result, 5 failures/600s -> 429) on principal/teacher/guardian/super-admin login.
- NEW app/api/v1/{__init__,deps,public,quest,ops}.py: tenant-isolated quest router (staff_context, assert_quest_owned -> 404 cross-tenant, AI credit consume/release, ZERO_AI_EMERGENCY block), student quests, school telemetry, super-admin plans/worlds/ai mode/providers/usage; main.py mounts v1 at /api/v1 + /api/version; legacy routers NOT mounted (404).
- Dockerfile, docker-compose.yml (api + postgres/mysql profiles), requirements (+pytest-asyncio), pyproject asyncio_mode=auto, .env.example key REMOVED (the old key AQ.Ab8... was real-looking: ROTATE IT), tests/conftest.py async httpx ASGITransport.
KEY FINDING: Windows command sandbox blocks loopback sockets (WinError 10013, asyncio socketpair hangs = the old pytest hangs). ALL python/pytest runs that use asyncio MUST be exec'd with network=true (justification: local loopback only).
TODO: conftest login key is access_token (fix), update test_platform_service (plan FREE_TRIAL), rewrite test_api/test_school/test_school_game_contract for /api/v1, add new tests (db dialect, plans/quota, worlds/plans, legacy 404, tenant isolation, brute force, enforce_curriculum), run pytest per file with timeout, godot gates rerun, db hash check, completion log.

## SPRINT A COMPLETION LOG (2026-11-23 01:25)
- pytest 80/80 pass (network:true needed: sandbox blocks loopback, WinError 10013). sync_contracts OK; verify_godot_structure PASS (48 units); check_scripts 49/0; test_objective_contracts 8/0; PHASE12_FLOW failed=0; play2be.db SHA256 C71DA3EA...0452 unchanged.
- Fixes: enforce_curriculum self-initialises config tables (platform indexes deferred); generate_quest feeds curriculum violations into the 1 corrective retry; tests use g4-compliant fixtures.
- Sprint B starting: AI engine, 16 seed quests, modular portal, ARCHITECTURE.md, E2E.

## SPRINT B CHECKPOINT (2026-11-23 01:40)
- DONE: 16 seed quests (.work/gen_seeds.py -> app/data/seed_quests/seed_g*_*.json; old 7 files still present, must be removed/validated), ai-agents/layer3_router/router.py (AIRouter: DB providers, singleflight, circuit breaker, atomic USD reservation, ledger, run_sync), prompts/pedagogical_author_ar.txt + contract_repair_ar.txt.
- TODO: layer2_author/author.py, layer1_synthesizer/synthesizer.py, backend bridge (sys.path) wired into v1/quest.py /generate + ops.py, seed-quest startup test, portal split (css/js/roles), static mounts check, ARCHITECTURE.md, QA doc export section, live uvicorn E2E, final readiness report. Sprint A: pytest 80/80, DB hash unchanged.

## SPRINT B MILESTONE 2 (2026-11-23 01:42)
- Layer1 synthesizer, Layer2 author, ai_engine bridge written; v1 /quest/generate rewired to engine, new /quest/synthesize, super-admin PUT /ai/pricing and POST /ai/providers/{id}/test added. Full pytest: 96 passed. Not yet: dedicated AI-engine tests, old-seed cleanup, portal split, ARCHITECTURE.md, QA export doc, live E2E, final report.

## PRODUCTION LAUNCH READINESS REPORT (2026-11-23 02:10)
Deliverables: Godot client (Sprint A), multi-dialect /api/v1 backend with RBAC + tenant isolation, commercial plans/quotas, sovereign 3-layer AI engine (services/ai-agents: layer1 synthesizer, layer2 author w/ auto-repair + 1 retry, layer3 router w/ singleflight, circuit breaker, atomic USD reservation, ai_usage_ledger), 16 curriculum seed quests (g4-g7 x sci/math/soc/ict, 14 mechanics; 7 legacy seeds incl. 54-byte stub removed), modular RTL portal (index.html, css/styles.css, js/api.js, js/app.js, js/roles/{principal,teacher,parent,super_admin}.js), new endpoints: quest/synthesize, super-admin ai/pricing + providers/{id}/test, school/classrooms/{id}/skills (radar+heatmap), guardian/children. Docs: ARCHITECTURE.md, MANUAL_QA_WALKTHROUGH.md export section.
Verification: pytest 129/129 passed (incl. 28 AI-engine tests, portal/insights tests); live uvicorn 127.0.0.1:8019 HTTP lifecycle (tools/lifecycle_check.py) 34/34 passed incl. GET /, /css/styles.css, /js/app.js = 200, super-admin -> principal -> teacher -> parametric quest -> AI generate (503 without provider key, credit released) -> lab 6-digit PIN -> student telemetry -> radar/heatmap -> principal device reset; sync_contracts --check OK; verify_godot_structure PASS (30 props, 9 voxels); check_scripts total=49 failed=0; QUEST_PARSER_CONTRACTS passed=8 failed=0; PHASE12_FLOW failed=0.
KNOWN GAPS (honest): (1) Godot --autotest e2e_runner: 25 passed / 7 failed. All 7 failures are 401 Unauthorized because the autotest harness predates the secured v1 API and has no student bearer token (quest fetch fell back to bundled; telemetry not flushed). Needs the harness to perform /student/login before launch; real client uses ClassJoinOverlay. (2) No AI provider key configured: AI generation returns 503 until a Gemini key or Ollama provider is enabled in Super-Admin (parametric Layer-1 works). (3) Portal JS passed node --check and served 200, but was not browser-tested. (4) Windows client zip not exported/published (client-download reports unavailable). (5) A Gemini key previously found in .env.example was removed; rotate it.
Temp dirs deleted. play2be.db SHA256 = C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452 (expected C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452).
## CHECKPOINT 2026-11-23 (Sprint B complete)
- Sprint B delivered: 3-layer sovereign AI engine, 16 validated g4-g7 seed quests, modular RTL portal, ARCHITECTURE.md, ROADMAP.md.
- Verification: pytest 129/129, tools/lifecycle_check.py 34/34, contracts/structure/check_scripts/parser/phase12 gates green.
- play2be.db SHA256 C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452 (unchanged).
- e2e_runner.gd harness now authenticates via --student-code/--student-pin (or PLAY2BE_E2E_* env) and optional --staff-token.


## FINAL CLOSEOUT 2026-11-23
- Authenticated Godot E2E (live temp server, tools/live_e2e.py): student login OK; passed=27 failed=6. Failures: active-endpoint source, stage-once, 4 telemetry-stored checks. Cause: harness expects legacy sample quest metals_nonmetals_01 (PROXIMITY_SETTLE, desert_zone_1) which the grade curriculum validator rejects (422 for g4/g6/g7), so the assigned quest differs. Not 32/32; backend/scripts untouched.
- Browser check (tools/browser_check.js, Edge CDP): did NOT complete (fatal empty, CDP startup). Portal JS passes node --check; role views not browser-verified.
- play2be.db SHA256 C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452 (expected C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452); temp dirs removed.



## MULTI-ROLE E2E CHECKPOINT 2026-11-23 03:13
- Surgical harness update completed in tools/live_e2e.py and apps/godot-client/tests/e2e_runner.gd only. No production backend or Godot runtime files modified.
- Full temporary-server lifecycle: all_steps_ok=True; Super-Admin plans/worlds/AI usage, Principal signup/entitlements/two g4 classrooms/invite rotation, Teacher approval/multi-quest assignment/storyboard checks, g5-to-g4 curriculum rejection (422), P2B credentials, 6-digit lab PIN, Guardian registration/approval/login/child radar and history all passed.
- Authenticated Godot gameplay: passed=30 failed=0. Server quest_a and quest_b were present; classroom-2 quest was absent; quest_a was fetched from /quest/active with source=assigned; dynamic DISCOVER_SIGN, HARVEST and CRAFT_COMBINE objectives completed; telemetry was stored; frame budget passed.
- Safety: temp_dir_removed=True; play2be.db SHA256=C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452; db_unchanged=True.
- Browser CDP check remains non-conclusive: browser_check returned an empty fatal report in the live run, so browser DOM/RTL role navigation is not claimed as verified. The API and Godot role journey passed.
