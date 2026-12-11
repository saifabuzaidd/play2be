# Play2Be continuation handoff

**Workspace:** `C:\1OTHER\GODOT\Dev_Play2Be`  
**Status:** Partial implementation; not production-ready or fully verified.

## Work completed in this continuation

- Replaced the legacy dashboard page with an Arabic, role-aware portal wired to the live platform endpoints for school signup, principal/teacher login, teacher and parent registration, principal approval queues, classroom creation, student roster/credential operations, home-device reset, lab-session start/check-in decisions, invite-code rotation, entitlements, and super-admin KPI/school plan/expiry/AI-credit/status controls.
- Staff bearer tokens are held in `sessionStorage`; the browser is never sent stored PIN/password hashes. One-time school invite/student credentials are displayed after the relevant API operation. The classroom grade dropdown filters the API catalog to the four v1.0 Egyptian grade labels.
- Added an explicit super-admin expiry-clear path (`expires_at: null`) and enabled `PATCH` in the FastAPI CORS method list for external dashboard origins. A dashboard opened from `file://` now defaults its API address to `http://127.0.0.1:8000/api`; when served by FastAPI, same-origin remains the default.
- Authenticated student telemetry now rejects suspended/expired school access before storing data.
- Added `HashingContext` to the Godot structure verifier's engine built-in allow-list; it was the sole false-positive in the prior static check.
- Existing SQLite data was not modified or cleaned. No database backup or deletion was performed.

## Verification evidence

| Check | Result |
|---|---|
| Python `compileall` after latest backend edits | Pass |
| Focused access-code/bootstrap/platform tests after latest backend edits | **12/12 passed** |
| Dashboard inline JavaScript syntax (`node --check`) | Pass |
| Godot static resource/sidecar/JSON/registry verifier | Pass: 68 GDScript files, 224 Godot text resources, 14 JSON files, 523 literal `res://` references, 168 UID/import sidecars, registry 30 props + 9 voxels |
| Godot headless editor import in this continuation | Not rerun: no Godot executable was found in the searched workspace/common install roots. Inherited notes record a prior headless parse pass after the earlier login/tablet changes; that is not a fresh verification of this checkpoint. |
| Broad `pytest -q` | Stopped by the user while running; no result is claimed and it was not restarted. |
| Full live HTTP school-to-game/super-admin E2E | Not run. A prior full HTTP E2E attempt was canceled, and it must not be restarted without the user's explicit permission. |

## Open requirements / blockers

1. The legacy public school, roster, telemetry, quest authoring/assignment/read endpoints still need a security cutover and cross-school authorization review. The new dashboard uses the platform routes, but this does not secure all older endpoints.
2. Only **7** JSON seed files currently exist under `services/backend-api/app/data/seed_quests`; the requirement for at least 15 validated Egyptian-curriculum quests is unmet. No copied filler quest files were added.
3. The dashboard does not yet provide the complete quest-generation/review/assignment workflow or the full talent/skill heatmap experience.
4. Godot's newest requested loading screen with 12+ rotating facts, full revised UI/mouse-transition checks, objective-contract runtime checks, and fresh import/compile pass are not verified here.
5. Full HTTP E2E, test-user cleanup, and database cleanup/backup remain blocked/unperformed. Do not clean `services/backend-api/data/play2be.db` without first backing it up and completing an authorized verification flow.
6. The attempted broad local Python suite was stopped while running, so only the focused 12-test subset is a confirmed current backend test result.

## Launch instructions

### Backend API and dashboard

In PowerShell:

```powershell
Set-Location 'C:\1OTHER\GODOT\Dev_Play2Be\services\backend-api'
& 'C:\1OTHER\GODOT\Dev_Play2Be\.work\tools\python312\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open the dashboard at `http://127.0.0.1:8000/`; health is at `http://127.0.0.1:8000/api/health`.

### Super-admin login

Use the **مدير النظام** tab and the value of `SUPER_ADMIN_PASSWORD` from `services\backend-api\.env`. If it was missing, the backend creates a strong value on first startup. To read it locally in PowerShell:

```powershell
(Select-String -Path 'C:\1OTHER\GODOT\Dev_Play2Be\services\backend-api\.env' -Pattern '^SUPER_ADMIN_PASSWORD=').Line.Split('=', 2)[1]
```

Treat that value as a secret; do not paste it into chat or share it with school users.

### Godot client

With Godot 4.x installed and available on `PATH`:

```powershell
godot --path 'C:\1OTHER\GODOT\Dev_Play2Be\apps\godot-client'
```

The executable was not locatable on this desktop through the paths searched during this continuation, so the command is an exact project invocation but cannot be claimed as executed here.
