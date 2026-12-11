# Play2Be — Final Engineering Handoff

**Workspace:** `C:\1OTHER\GODOT\Dev_Play2Be`  
**Verification date:** 2026-11-20  
**Runtime checked:** Godot 4.7.2, Python 3.12.8 (workspace portable runtime), Node.js 24  
**Operating mode:** single-player, offline gameplay; network I/O only at safe transitions

## 1. Executive summary

Play2Be now has a modular Godot 4 client, a FastAPI/SQLite school and quest service, a static teacher portal served by FastAPI, and shared JSON contracts. The game loads teacher-approved quest documents, validates them locally, stages one quest at a time, and evaluates objectives through registered deterministic handlers and gameplay signals. Gemini is server-side quest-authoring only; active gameplay does not call an LLM. Game telemetry uses opaque anonymous UUIDs, is buffered locally, and synchronizes at safe transitions.

The current portal continuation added class creation, roster entry and class filtering; made failed skill-data loads explicit rather than drawing a fabricated 50% radar; and added an editable teacher review step plus an explicit class/global approval-and-assignment action. The Godot structure verifier was corrected to recognize additional Godot built-ins and local enum/preload symbols. The portal README was updated to match its actual capabilities.

**The local verification gates passed, but the current extended live online playtest is not verified.** A prior 32/32 end-to-end run is recorded in `.work/reports/professional_upgrade_report.md`; that run predates the latest class-assigned hub changes and is historical baseline only. In this session, a fresh isolated live server did not become reachable at loopback, and the full pytest suite remains blocked by Windows TestClient/AnyIO local socket initialization. These are reported as blocked, not as passes.

## 2. Architecture and directory map

```text
C:\1OTHER\GODOT\Dev_Play2Be\
├── apps/
│   ├── godot-client/                   Godot 4.7 single-player client
│   │   ├── project.godot
│   │   ├── scenes/                     Main level and gameplay scenes
│   │   ├── scripts/
│   │   │   ├── core/                   EventBus, GameManager, AudioManager, registries
│   │   │   ├── network/                NetworkBridge; safe-transition HTTP boundary
│   │   │   ├── quests/                 Parser, manager, evaluator, objective plugins
│   │   │   │   └── handlers/           14 registered deterministic objective handlers
│   │   │   ├── telemetry/              Anonymous buffered EventTracker
│   │   │   ├── ui/                     HUD, class join, story hub, waypoint beacon
│   │   │   └── world_gen/              Voxel manager, builder, environment systems
│   │   ├── data/                       Bundled quest and story/landmark data
│   │   ├── prefabs/                    30 props and voxel resources
│   │   ├── assets/audio/               Generated ambience loops and imported resources
│   │   └── tests/                      Script compile, objective contracts, E2E runner
│   └── teacher-dashboard/              Static Arabic teacher portal, served at GET /
│       ├── index.html                  Class, roster, device link, radar, quest workflows
│       ├── README.md
│       ├── avatars/
│       └── logo/
├── services/
│   ├── backend-api/                    FastAPI + SQLite service
│   │   ├── app/api/routes/              Quest, school/classroom, telemetry/student routes
│   │   ├── app/services/                Validation, generation, storage, analytics, skills
│   │   ├── app/prompts/                 Server-only Gemini authoring instructions
│   │   ├── app/data/                    Sample and seed quests
│   │   └── tests/                       API, school, and game-contract tests
│   └── ai-agents/                       Reserved, not an active runtime dependency
├── packages/contracts/                 quest_schema.json, prefab_registry.json, landmarks.json
├── tools/verify_godot_structure.py      Godot paths/UIDs/sidecars/registry verifier
├── .work/                               Logs, test scripts, diagnostic DB and prior report
└── outputs/Play2Be_Final_Handoff_Report.md
```

The runtime boundary is: teacher portal → FastAPI validates/authors/stores → teacher reviews and assigns → Godot fetches at startup/safe transition → local `QuestParser` validates → `QuestManager` stages once → objective handlers react to game signals → telemetry buffer uploads later. SQLite is the persistent school/quest/telemetry store. The source assets are not moved by the verifier, which checks resource references and UID/import sidecars in place.

## 3. Implemented product checklist

### Godot gameplay and runtime

- [x] Startup offers class join and a quest/story hub; autotest startup can bypass normal entry flow.
- [x] Anonymous UUID and classroom ID are persisted after a server-issued class-seat claim.
- [x] Joined players retrieve their assigned quests; unjoined online players see teacher-approved quests; offline play falls back to locally validated/cached quests.
- [x] `NetworkBridge` is the HTTP boundary. Runtime gameplay is offline and objective evaluation is deterministic.
- [x] Quest staging is guarded against duplicate loads. `QuestManager._process` is reserved for timer/timed-hint/time-limit ticking; objective updates are reactive to gameplay signals.
- [x] Modular waypoint beacon, target HUD feedback, Socratic prompts, misconception cooldowns, reward/completion signals, and event-driven audio are wired into the quest loop.
- [x] 14 objective handlers are currently registered: `DISCOVER_SIGN`, `HARVEST`, `CRAFT_COMBINE`, `PROXIMITY_SETTLE`, `ROUTE_BUILD`, `PLACE_BIOME`, `VOXEL_DIG`, `RATIO_BALANCE`, `PLACE_VOXEL`, `GEOMETRY_BUILD`, `SORT_CLASSIFY`, `SEQUENCE_ORDER`, `FLOW_CONNECT`, `MEASURE_BALANCE`.
- [x] No multiplayer, real-time sync, or runtime Gemini calls were introduced.

### Teacher portal and backend

- [x] Portal can create classes from the school catalog, add roster names, display class join codes, filter roster by class, link anonymous game devices, inspect a student's radar, and read recent telemetry.
- [x] Lesson generation stores validated drafts; review UI edits title, concept, story text and difficulty before approval.
- [x] Assignment UI can target one or more classrooms and optionally set a global active quest for otherwise-unassigned devices.
- [x] SQLite-backed school, class, roster, quest, assignment and telemetry routes are present; quest drafts are teacher-approved before assignment.
- [x] Student skills derive from telemetry rather than a fabricated portal baseline; server-side scoring uses accuracy and hint-use weighting. PII-like identifiers are rejected.
- [x] Gemini credentials remain server-side. If no key is configured, generation returns a clear 503 instead of making a browser-side call.
- [x] The canonical prefab registry remains exactly 30 prop scenes plus 9 voxel resources (39 total).

### API areas

| Area | Implemented routes / behavior |
| --- | --- |
| Health and portal | `GET /api/health`, `GET /` |
| School | `GET /api/school`; grade, subject and teacher CRUD; classroom CRUD; roster management; classroom overview and CSV report |
| Class join | `GET /api/classrooms/join/{join_code}`; `POST /api/classrooms/join/{join_code}/claim` returns stable anonymous UUID |
| Quests | Generate, validate, import, template, registry, list/detail, edit/review, approve, assign/unassign, active fetch; student-specific active retrieval |
| Student hub | `GET /api/students/{student_uuid}/quests` returns assigned campaign entries and completion state |
| Telemetry/skills | Buffered `POST /api/telemetry/event`, recent-event reads, student linking, skills radar, recommendations/reports; identifier validation |

## 4. Verification results

| Check | Exact result |
| --- | --- |
| Godot headless editor import | **PASS**, exit 0 |
| GDScript compile script | **PASS**, 44/44 scripts, zero failed, autoloads active |
| Objective/parser contracts | **PASS**, 8 passed / 0 failed |
| Headless runtime smoke | **PASS**, exit 0; world initialization reached and quit normally |
| Godot structure/reference verifier | **PASS**: 68 GDScript files, 224 Godot text files, 14 JSON files, 222 UID tokens, 168 UID/import sidecars, 512 literal `res://` references, registry 30 props + 9 voxels |
| Backend tests avoiding TestClient | **PASS**, 14 passed: 12 API-independent validation/generation/contract cases plus 2 direct class-join/anonymous-UUID/telemetry contract cases |
| Teacher portal static audit | **PASS**: Node syntax check; 9 inline handlers resolve; 25 static DOM IDs are unique; no missing local portal assets |
| Ambient WAVs | **PASS**: both files decode; mono PCM16, 22,050 Hz, 18 seconds each; Godot `.import` files present |
| Full pytest suite | **BLOCKED**, not passed: 33 tests collect. The TestClient/AnyIO startup path stalls before the first test body while Windows asyncio/socketpair falls through to local TCP accept. Diagnostics are retained in `.work/debug/pytest_threads.log`. The 14 non-TestClient tests above pass. |
| Current live online Godot E2E | **BLOCKED**, not passed: the isolated Uvicorn attempt on `127.0.0.1:8011` did not become ready within 20 seconds; captured stdout/stderr were empty and the temporary process was stopped. This is consistent with the local transport limitation, but does not prove an online game flow. |
| Prior E2E baseline | **Historical only**: the earlier report records 32/32, before the latest joined-student hub changes. Do not treat it as current verification. |

Godot exits with non-blocking engine/add-on warnings: deprecated interpolation compatibility, Terrain3D editor texture-save notice, and headless dummy-renderer resource/RID leak warnings. No script parse failures occurred.

## 5. Launch commands

### Start FastAPI and the portal

Open PowerShell and run:

```powershell
$root = 'C:\1OTHER\GODOT\Dev_Play2Be'
$python = Join-Path $root '.work\tools\python312\python.exe'
Set-Location (Join-Path $root 'services\backend-api')
& $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then visit **http://127.0.0.1:8000/** for the teacher portal or **http://127.0.0.1:8000/docs** for API docs. The same FastAPI process serves the portal; no separate frontend server is required. Configure `GEMINI_API_KEY` in `services\backend-api\.env` and restart the service only if live quest generation is needed. Without it, browsing, templates, approval and offline quest flows remain available, but Gemini generation returns 503.

### Open the game in the editor or run it directly

```powershell
$godot = 'C:\1OTHER\2SAIF\ENGINEERING SOFTWARES\Godot\Godot_v4.7.2-stable_win64_console.exe'
$project = 'C:\1OTHER\GODOT\Dev_Play2Be\apps\godot-client'
& $godot -e --path $project
```

To run without the editor:

```powershell
& $godot --path $project
```

For a local API override, pass Godot client options after `--`, for example:

```powershell
& $godot --path $project -- --api=http://127.0.0.1:8000
```

### Verification commands

```powershell
$root = 'C:\1OTHER\GODOT\Dev_Play2Be'
$godot = 'C:\1OTHER\2SAIF\ENGINEERING SOFTWARES\Godot\Godot_v4.7.2-stable_win64_console.exe'
$project = Join-Path $root 'apps\godot-client'
$python = Join-Path $root '.work\tools\python312\python.exe'

& $godot --headless --editor --path $project --quit
& $godot --headless --path $project -s res://tests/check_scripts.gd
& $godot --headless --path $project -s res://tests/test_objective_contracts.gd
& $godot --headless --path $project --quit-after 5
Set-Location $root
& $python tools\verify_godot_structure.py

# Full suite (known to stall at Windows TestClient/AnyIO startup in this session)
Set-Location (Join-Path $root 'services\backend-api')
& $python -m pytest -q -p no:cacheprovider
```

An autotest run requires the API to be reachable and the test quest to be active first. The following command is provided for a normal desktop/network environment; it was **not** verified successfully in the current session:

```powershell
& $godot --headless --path $project res://scenes/levels/MainLevel.tscn -- --autotest --reset-progress --student-id=e2e_anonymous_01 --api=http://127.0.0.1:8000
```

## 6. Remaining verification / release gates

1. Rerun all 33 pytest cases on a Windows test environment where Starlette TestClient/AnyIO can create its local socket transport, or adjust the harness to use a supported ASGI transport. Do not mark the blocked tests as passed.
2. Run the extended school-to-game-to-telemetry scenario against an actual reachable local API: create class and roster, claim seat, create/review/approve/assign a quest, fetch via joined student's game hub, complete gameplay, and verify telemetry/skills in the portal.
3. Browser click-through of the new portal forms and actual export/device testing remain needed; static JavaScript syntax and handler resolution are not a visual or live-browser acceptance test.
4. Before school deployment, perform real-GPU frame profiling, accessibility and child playtesting, privacy/security/legal review, and live Gemini-generated quest QA. No claim of school-production certification is made by this technical handoff.
