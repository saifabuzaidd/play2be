# Play2Be

<div align="center">

**An offline-first 3D learning game and school platform for Egyptian classrooms.**

[![Godot](https://img.shields.io/badge/Godot-4.7.2-478cbf?logo=godot-engine&logoColor=white)](https://godotengine.org/)
[![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Python](https://img.shields.io/badge/Python-3.12+-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-Owner%20controlled-lightgrey)](#license)

[View the repository](https://github.com/saifabuzaidd/play2be)  

</div>

## About the project

Play2Be turns a teacher's lesson topic into a validated 3D quest. Students learn by exploring, building, sorting, measuring, and completing objectives inside a Godot game. Teachers and guardians follow progress through an Arabic RTL portal.

The platform is designed for Egyptian schools. Gameplay remains responsive when the server is unavailable because quest play is offline-first and network synchronization happens at safe transitions.

> **3rd Place — GenAI Hackathon for Education 2026**
>
> Issued by Egypt University of Informatics · October 2026
>
> 228 teams competed, 32 teams pitched, and Play2Be reached the podium.
>
> This repository contains the updated version of Play2Be following the winning prototype.

## Why Play2Be

Many students spend school hours with static textbooks and retain little of what they read. Play2Be changes the learning activity itself: a teacher provides a lesson topic, the platform turns it into a structured quest, and students practise the concept by playing through it. Their progress and skill signals are then available to the classroom team.

## What is included

### Student game

- Godot 4.7.2 3D voxel gameplay.
- Offline quest cache and safe-transition server synchronization.
- Arabic HUD, waypoints, objectives, rewards, and classroom join flow.
- Fourteen canonical objective modes validated through shared contracts.

### School platform

- FastAPI services for schools, principals, teachers, students, guardians, quests, telemetry, curriculum, and entitlements.
- Multi-tenant classroom isolation and approval gates.
- Crockford Base32 access codes with role-specific prefixes.
- Four-digit student PINs and six-digit lab-session PINs.
- Anonymous student telemetry using server-issued UUIDs.

### Teacher and guardian portal

- Arabic RTL role-aware dashboard.
- Principal, teacher, guardian, and super-admin workflows.
- Classroom, roster, invite, approval, lab-session, skills, and quest views.

### Quest authoring

- Deterministic quest synthesis from curriculum units.
- Optional server-side AI authoring through an environment-provided provider key.
- Schema validation, curriculum validation, review, approval, and assignment.
- Gameplay never calls an LLM directly.

## Award and project context

Play2Be won **3rd Place at the GenAI Hackathon for Education 2026**, issued by Egypt University of Informatics in October 2026.

The journey included **228 competing teams** and **32 pitching teams**. This repository is the updated platform version after the winning prototype.

## Architecture

```text
Teacher / Principal / Guardian Portal
              │
              ▼
        FastAPI platform
  auth · schools · quests · telemetry
              │
        shared JSON contracts
              │
              ▼
       Godot 4.7.2 client
  QuestParser → QuestManager → HUD
              │
              ▼
      Offline-first gameplay
```

The repository keeps the following boundaries explicit:

- `packages/contracts/` is the canonical contract source.
- `apps/godot-client/data/contracts/` contains the runtime contract bundle.
- Godot worlds are separate from quest handlers.
- Backend quest payloads remain opaque JSON at the client boundary.
- Secrets stay server-side and are never sent to the game client or browser.

## Technology stack

| Area | Technology |
|---|---|
| 3D client | Godot 4.7.2, GDScript, voxel gameplay |
| Backend | Python 3.12+, FastAPI, Uvicorn, Pydantic |
| Storage | SQLite by default; optional MySQL or PostgreSQL drivers |
| Portal | HTML, CSS, vanilla JavaScript, Arabic RTL |
| Contracts | JSON schemas, manifests, registries, and telemetry definitions |
| Verification | pytest, Godot headless checks, Node syntax checks, live temporary-directory E2E |

## Repository layout

```text
apps/godot-client/        Godot project, scenes, runtime scripts, contracts, and tests
apps/teacher-dashboard/   RTL teacher, principal, guardian, and admin portal
services/backend-api/     FastAPI service, storage, curriculum, AI bridge, and tests
packages/contracts/       Canonical cross-service JSON contracts
tools/                    Structure, contract, lifecycle, and live E2E utilities
outputs/                  Verification and handoff documents
```

## Prerequisites

- Windows, macOS, or Linux for backend and portal development.
- Python 3.11 or newer. Python 3.12 is recommended.
- Godot 4.7.2 for the client and Godot checks.
- Node.js 20 or newer for portal JavaScript checks.
- Git.
- Optional Gemini API access for server-side quest authoring.

## Installation

Clone the repository and create a local environment file from the safe template:

```powershell
git clone https://github.com/saifabuzaidd/play2be.git
cd play2be
Copy-Item .env.example .env
```

Create a Python environment and install the backend dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r services\backend-api\requirements.txt
```

Replace the placeholder values in `.env` with strong local values. Never commit `.env`, provider keys, passwords, database files, or exported credentials.

## Run the backend and portal

```powershell
cd services\backend-api
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open the portal at [http://127.0.0.1:8000/](http://127.0.0.1:8000/).

Useful local endpoints:

- Health: [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health)
- API documentation: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

The default local database is created under the configured data directory. Use an isolated temporary data directory for tests. Never point test commands at production `play2be.db`.

## Run the Godot client

Open `apps/godot-client/project.godot` in Godot 4.7.2 and run the project. To override the API URL from the command line:

```powershell
& 'C:\Path\To\Godot_v4.7.2-stable_win64_console.exe' `
  --path apps\godot-client `
  -- `
  --api=http://127.0.0.1:8000
```

The client also supports cached quest data when the server is unavailable. Network activity is kept out of objective evaluation and gameplay loops.

## Environment variables

| Variable | Required | Purpose |
|---|---:|---|
| `SUPER_ADMIN_PASSWORD` | Admin operations | Super-admin authentication secret. |
| `PLAY2BE_ACCESS_CODE_PEPPER` | Yes | Pepper for access-code digests. |
| `PLAY2BE_DEVICE_SECRET` | Yes | Device-fingerprint signing secret. |
| `PLAY2BE_DATA_DIR` | No | Local runtime data directory. |
| `PLAY2BE_API_URL` | No | Client or portal API base URL. |
| `PLAY2BE_CORS_ORIGINS` | No | Comma-separated browser origins. |
| `DATABASE_URL` | No | MySQL or PostgreSQL connection URL. Empty uses SQLite. |
| `GEMINI_API_KEY` | No | Server-side quest-authoring provider key. |
| `GEMINI_MODEL` | No | Provider model name. |

See [.env.example](.env.example) and [services/backend-api/.env.example](services/backend-api/.env.example) for safe templates. The templates contain placeholders only.

## Verification commands

Run the backend tests:

```powershell
cd services\backend-api
python -m pytest tests -q -p no:cacheprovider
```

Run the Godot script check:

```powershell
& 'C:\Path\To\Godot_v4.7.2-stable_win64_console.exe' `
  --headless --path apps\godot-client `
  -s res://tests/check_scripts.gd
```

Run the structure verifier from the repository root:

```powershell
python tools\verify_godot_structure.py
```

Run the live multi-role E2E utility only with its isolated temporary data directory:

```powershell
python tools\live_e2e.py
```

The live utility starts a temporary Uvicorn server, exercises Super-Admin, Principal, Teacher, Student, and Guardian flows, and deletes the temporary directory in `finally`.

## Security and data handling

- Local environment files, database files, private keys, credentials, dependency folders, caches, logs, and build output are excluded by `.gitignore`.
- The production SQLite database is not part of this repository.
- Provider keys are server-side only.
- The portal uses short-lived browser sessions and never receives student PIN hashes.
- Student telemetry uses anonymous server-issued UUIDs.
- Quest payloads are validated against shared contracts before staging.

To report a security issue, contact the repository owner privately. Do not publish credentials or exploit details in an issue.

## Current project status

The latest recorded temporary-server journey covered all five roles and completed with **30 Godot checks passed and 0 failed**. Browser CDP verification remains environment-dependent. The Windows client is not included as an exported release binary in this repository.

## Team

- [Youanes Maher Tadros Attia](https://github.com/YouanesAttia) — Team member
- [Norhan-Elgamel](https://github.com/Norhan-Elgamel) — Team member
- [mohamed-osama12680](https://github.com/mohamed-osama12680) — Team member

## License

The source is published for project review, demonstration, and continued development. Commercial use, redistribution, and licensing terms are controlled by the project owner. Contact the repository owner before using Play2Be in a commercial product.
