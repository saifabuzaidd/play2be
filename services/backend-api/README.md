# Play2Be backend API

FastAPI service that authors quests with Gemini (asynchronously, outside gameplay), validates them against the shared contract, stores teacher approvals, serves the active quest to the game, receives buffered telemetry, and serves the teacher portal.

## Configuration

Copy `.env.example` to `.env` in this directory:

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | empty | Server-side Gemini key. Never sent to the browser. Without it, `/api/quests/generate` returns a clear error. |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Generation model. |
| `PLAY2BE_DATA_DIR` | `./data` | SQLite database (`play2be.db`) and `tasks_archive/`. |
| `PLAY2BE_CORS_ORIGINS` | `*` | Comma-separated allowed origins. |

The master prompt lives in `app/prompts/quest_master_prompt.txt` (11 landmarks with coordinates, 30 props, 9 voxels, Egyptian Arabic voice). Generated quests are validated against `packages/contracts/quest_schema.json` plus semantic rules (canonical asset IDs, landmark IDs, grid clamping to ±10, objective targets must be spawned or in `initial_inventory`) and archived to `data/tasks_archive/`.

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | `/` | Teacher portal (`apps/teacher-dashboard`). |
| GET | `/api/health` | Health and Gemini availability. |
| POST | `/api/quests/generate` | `{lesson_text, student_id?}` → Gemini draft, validated, archived (status `draft`). |
| POST | `/api/quests/validate` | Validate a quest document without storing it. |
| POST | `/api/quests` | Import a quest document (validated). |
| GET | `/api/quests` | List stored quests and the active pointer. |
| GET | `/api/quests/{quest_id}` | Fetch one quest. |
| POST | `/api/quests/activate` | `{quest_id}` or `{quest}` → teacher approval; becomes the active quest (SQLite + RAM). |
| GET | `/api/quests/active` | `{quest, source: active|sample, version}`; falls back to a bundled sample. |
| POST | `/api/telemetry/event` | Single event or `{events:[{student_uuid, event_type, quest_id, payload, client_ts}]}` → `{stored}`. |
| GET | `/api/telemetry/recent` | `?limit=&student_uuid=` recent events (diagnostics). |
| GET | `/api/students` | Roster plus unlinked anonymous devices. |
| POST | `/api/students/link` | Link an anonymous device UUID to a teacher-side student id. |
| GET | `/api/students/{student_id}/skills` | engineering, logic, creativity, mathematics, planning + radar view. |

Student identifiers are anonymous tokens (`^[A-Za-z0-9_-]{6,64}$`); no PII is accepted.

## Run

```powershell
cd services\backend-api
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Activate the bundled test quest (PowerShell):

```powershell
$q = Get-Content -Raw -Encoding UTF8 ..\..\apps\godot-client\data\quests\test_quest.json | ConvertFrom-Json
$body = [Text.Encoding]::UTF8.GetBytes((@{ quest = $q } | ConvertTo-Json -Depth 30))
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/quests/activate -ContentType 'application/json; charset=utf-8' -Body $body
```

## Tests

```powershell
cd services\backend-api
$env:PYTHONIOENCODING='utf-8'
python -m pytest -q -p no:cacheprovider     # 22 tests; Gemini is mocked, no key needed
```
