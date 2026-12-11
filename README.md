# Play2Be

Play2Be is an offline-first 3D learning game and school platform for Egyptian classrooms. Teachers turn lesson topics into validated quests. Students learn by exploring, building, sorting, measuring, and completing objectives in Godot. Teachers and guardians follow progress through an Arabic RTL web portal.

> **3rd Place — GenAI Hackathon for Education 2026**
>
> Issued by Egypt University of Informatics · October 2026
>
> 228 teams competed, 32 teams pitched, and Play2Be reached the podium.
>
> This repository contains the updated version of Play2Be following the winning prototype.

## Why Play2Be

Many students spend school hours with static textbooks and retain little of what they read. Play2Be turns a teacher's lesson topic into an interactive 3D quest, so students practise the concept through play while their progress and skills update for the classroom team.

## Key features

- Godot 4.7.2 3D client with offline-first quest play and safe-transition synchronization.
- FastAPI backend with school, principal, teacher, student, guardian, quest, telemetry, curriculum, and entitlement flows.
- Shared contract files for quest schemas, landmarks, prefabs, telemetry, and objective capabilities.
- Four v1.0 Egyptian grade levels: Grades 4, 5, 6 Primary and Grade 1 Preparatory.
- Fourteen canonical objective modes with manifest-driven quest validation and gameplay handlers.
- Zero-trust access codes, four-digit student PINs, six-digit lab-session PINs, approval gates, and anonymous student telemetry.
- Arabic RTL teacher and guardian portal with role-aware views.
- Deterministic quest synthesis and optional server-side AI authoring. Gameplay never calls an LLM.
- Classroom isolation and multi-tenant authorization boundaries.

## Technology stack

- **Game:** Godot 4.7.2, GDScript, voxel gameplay, JSON contracts.
- **Backend:** Python 3.12+, FastAPI, Uvicorn, Pydantic, SQLite by default.
- **Portal:** HTML, CSS, and vanilla JavaScript with RTL Arabic presentation.
- **Testing:** pytest, Godot headless checks, contract and structure verifiers, and temporary-directory live E2E tests.
- **Optional database drivers:** MySQL through PyMySQL or PostgreSQL through psycopg.

## Repository layout

```text
apps/godot-client/        Godot project, runtime scripts, scenes, contracts, and tests
apps/teacher-dashboard/   RTL teacher, principal, guardian, and admin portal
services/backend-api/     FastAPI service, storage, curriculum, AI bridge, and tests
packages/contracts/       Canonical cross-service JSON contracts
tools/                    Verification, lifecycle, and live E2E utilities
outputs/                  Handoff and verification documentation
```

## Prerequisites

- Windows, macOS, or Linux for the backend and portal.
- Python 3.11 or newer. Python 3.12 is recommended.
- Godot 4.7.2 for the client and Godot checks.
- Node.js 20 or newer for portal JavaScript syntax checks.
- Git for source control.
- Optional: a Gemini API key for server-side quest authoring.

## Installation and setup

Clone the repository and create a local environment file from the safe template:

```powershell
git clone https://github.com/saifabuzaidd/play2be-education-platform.git
cd play2be-education-platform
Copy-Item .env.example .env
```

Create a Python environment and install backend dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r services\backend-api\requirements.txt
```

Set strong local values in `.env`. Never commit `.env`, provider keys, passwords, database files, or exported credentials. `services/backend-api/.env.example` contains the backend-specific template.

## Run the backend and portal

```powershell
cd services\backend-api
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open the portal at [http://127.0.0.1:8000/](http://127.0.0.1:8000/). The API health endpoint is [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health), and interactive API documentation is available at `/docs`.

The default local database is created under the configured data directory. Do not use a production database for tests.

## Run the Godot client

Open `apps/godot-client/project.godot` in Godot 4.7.2 and run the project. The client accepts a server override after `--`:

```powershell
& 'C:\Path\To\Godot_v4.7.2-stable_win64_console.exe' --path apps\godot-client -- --api=http://127.0.0.1:8000
```

Gameplay is designed to continue from cached quest data when the server is unavailable. Network synchronization happens at safe transitions rather than inside objective evaluation.

## Environment variables

| Variable | Required | Purpose |
|---|---:|---|
| `SUPER_ADMIN_PASSWORD` | Yes for admin operations | Super-admin login secret. |
| `PLAY2BE_ACCESS_CODE_PEPPER` | Yes | Pepper for access-code digests. |
| `PLAY2BE_DEVICE_SECRET` | Yes | Device fingerprint signing secret. |
| `PLAY2BE_DATA_DIR` | No | Local runtime data directory. |
| `PLAY2BE_API_URL` | No | Client or portal API base URL. |
| `PLAY2BE_CORS_ORIGINS` | No | Comma-separated allowed browser origins. |
| `DATABASE_URL` | No | MySQL or PostgreSQL connection URL. Empty uses SQLite. |
| `GEMINI_API_KEY` | No | Server-side quest-authoring provider key. |
| `GEMINI_MODEL` | No | Provider model name. |

Use placeholder values from `.env.example` during setup and replace them only in the untracked `.env` file or deployment secret manager.

## Verification

Run backend tests from the repository root:

```powershell
cd services\backend-api
python -m pytest tests -q -p no:cacheprovider
```

Run the Godot script check:

```powershell
& 'C:\Path\To\Godot_v4.7.2-stable_win64_console.exe' --headless --path apps\godot-client -s res://tests/check_scripts.gd
```

Run the structure verifier:

```powershell
python tools\verify_godot_structure.py
```

The live E2E utility starts Uvicorn with an isolated temporary data directory, runs the multi-role school journey, and deletes that directory in `finally`. It must not be pointed at `services/backend-api/data/play2be.db`.

## Security and data handling

Secrets are supplied through environment variables. The repository excludes local environment files, database files, private keys, credentials, dependency directories, caches, logs, and build output. Production data is not part of the repository.

The portal stores short-lived bearer sessions in browser session storage. Student telemetry uses anonymous server-issued student UUIDs. Quest payloads remain opaque between backend and client, and the client validates them against shared contracts before staging them.

Report security issues privately to the repository owner rather than opening a public issue with exploit details.

## Project status

This repository is a working updated platform build. The automated multi-role temporary-server journey verifies Super-Admin, Principal, Teacher, Student, and Guardian flows. The authenticated Godot gameplay run completed with 30 passed and 0 failed in the latest recorded checkpoint. Browser CDP verification remains environment-dependent and is reported separately in `PROJECT_MEMORY.md`.
