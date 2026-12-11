# Play2Be Architecture and Team Blueprint

## 1. Monorepo hierarchy and ownership

```
packages/contracts/     SINGLE SOURCE OF TRUTH (prefab_registry, landmarks, capabilities_manifest, quest_schema, telemetry_schema)
  -> packages/curriculum/   g4..g7 unit scaffolds (grade -> subject -> units, allowed objective types, landmarks, assets)
  -> apps/godot-client/     Godot 4.7.2 client; data/contracts/ is a synced copy (tools/sync_contracts.py)
  -> services/backend-api/  FastAPI /api/v1, multi-tenant DB, seeds curriculum_rules from packages/curriculum
  -> services/ai-agents/    3-layer sovereign AI engine (layer1_synthesizer, layer2_author, layer3_router, prompts/)
  -> apps/teacher-dashboard/ modular RTL Arabic portal (served by the backend at /)
```

| Team | Owns | Must not touch |
|---|---|---|
| Contracts/Curriculum | `packages/*` | client/back-end code (they consume it) |
| Godot | `apps/godot-client/` (`worlds/`, `scripts/`, handlers) | backend quest logic; `data/contracts` is generated, never hand-edited |
| Backend/DB | `services/backend-api/` | prompts, portal assets |
| AI/Curriculum | `services/ai-agents/` | HTTP routing (only via `app/services/ai_engine.py`) |
| Portal | `apps/teacher-dashboard/` | backend; talks only to `/api/v1` through `js/api.js` |

Quest payloads are opaque JSON to the backend; only the Godot `handler_<type>.gd` modules interpret objectives. Worlds (`worlds/`) never reference quest logic.

## 2. Reliability and fault tolerance
- **Offline-first Godot runtime**: contracts and fonts ship inside the client; `network_config.json` is a one-line server URL.
- **Deterministic fallback**: Layer 1 (`POST /api/v1/quest/synthesize`) costs $0, uses no network and needs no AI credit. If every provider fails, teachers still build quests.
- **Circuit breaker** (Layer 3): rolling window of failures per provider opens the breaker, requests fail over by priority, a cooldown permits a half-open probe.
- **Atomic quota pre-reservation**: monthly USD cap is reserved in `ai_usage_ledger` inside one DB transaction before the call, settled afterwards. School AI credits are consumed before and released on failure.
- **Global mode**: `HYBRID_AUTO`, `LOCAL_ONLY` (only openai_compatible/Ollama), `ZERO_AI_EMERGENCY` (503 `ai_disabled`).
- **Parity gates** (run in CI): `python tools/sync_contracts.py --check`, `python tools/verify_godot_structure.py`, Godot `check_scripts.gd`, `test_objective_contracts.gd`, `test_phase12_flow.tscn`, and `pytest services/backend-api/tests`.

## 3. Horizontal scalability
- `/api/v1` is stateless: JWT-style bearer sessions stored in the DB, no process-local state except AI singleflight and breaker (per-instance, safe).
- `db.py` is a multi-dialect adapter: SQLite by default; MySQL/PostgreSQL via `DATABASE_URL` (drivers lazily imported). Run several API replicas behind a load balancer against one DB.
- **Singleflight**: identical concurrent AI prompts (hash of mode, kind, temperature, prompt) share one provider call.
- **Per-provider `asyncio.Semaphore`** bounds concurrency from `ai_provider_config`.

## 4. Zero-trust security and privacy
- Every record carries `school_id`; v1 dependencies (`deps.py`) bind the caller's session to its tenant and reject cross-tenant ids.
- Codes: Crockford Base32 + checksum, prefixes `TCH-`, `PAR-`, `CLS-`, `P2B-`; rotation invalidates old codes.
- Students: 4-digit home PIN bound to a SHA-256 hardware fingerprint of `OS.get_unique_id()`; 6-digit `lab_session_pin` for 45-minute lab sessions; principal can reset a device lock.
- Max 2 guardians per student; teacher and parent registration requires Principal approval.
- Login brute-force throttling; no student PII is exposed in telemetry or to other roles.
- Secrets (`SUPER_ADMIN_PASSWORD`, `PLAY2BE_ACCESS_CODE_PEPPER`, `PLAY2BE_DEVICE_SECRET`, provider keys) come from environment only; rotate any key ever committed.

## 5. The 3-layer AI engine
1. **Layer 1** `layer1_synthesizer/synthesizer.py`: deterministic parametric quest from DB `curriculum_rules` units.
2. **Layer 2** `layer2_author/author.py`: fills `prompts/pedagogical_author_ar.txt`, deterministic auto-repair (landmark, objective cap, time limit, forbidden items, Socratic `misconceptions_map`, hints), `enforce_curriculum()` + `validate_quest()`, then one bounded retry with `prompts/contract_repair_ar.txt`.
3. **Layer 3** `layer3_router/router.py`: DB-driven providers/pricing/mode, semaphore, breaker, singleflight, USD reservation, ledger.
The backend imports them only through `app/services/ai_engine.py` (the `ai-agents` hyphen prevents dotted imports).

## 6. Playbooks

### (a) Add a 15th objective mechanic
1. Add the type to `packages/contracts/capabilities_manifest.json` and its payload schema in `quest_schema.json`.
2. Create `apps/godot-client/.../handler_<type>.gd` (loaded via the manifest, never `DirAccess`).
3. Add the type to `allowed_objective_types` in the relevant `packages/curriculum/g*.json`.
4. Add a builder in `layer1_synthesizer/synthesizer.py` (`_build_objective`) and mention it in the author prompt rules.
5. `python tools/sync_contracts.py` then run all parity gates and pytest.

### (b) Activate a `coming_soon` world
1. Ship the scene in `apps/godot-client/worlds/` and register it in `dlc_manifest.json`; add landmarks to `packages/contracts/landmarks.json`.
2. Super-Admin portal -> World Catalog -> set status `active` (`PATCH /api/v1/super-admin/worlds/{id}`).
3. Add curriculum unit landmarks referencing it; sync contracts.

### (c) Add an LLM provider or prompt
1. Provider: Super-Admin portal -> AI providers (or insert into `ai_provider_config`: `provider_type` gemini | openai_compatible, base URL, model, key env var, priority, concurrency, monthly cap) and set pricing via `PUT /super-admin/ai/pricing`; verify with `POST /super-admin/ai/providers/{id}/test`.
2. Prompt: add `services/ai-agents/prompts/<name>.txt` with `{PLACEHOLDERS}`, load it in Layer 2 via `_template()`, add a test in `tests/test_ai_engine.py`.

### (d) Add a portal role module
1. Create `apps/teacher-dashboard/js/roles/<role>.js` exporting `render(root, ctx)` and register it in `js/roles` map in `js/app.js` and a `<script>` tag in `index.html`.
2. Use only `js/api.js` helpers; add the backend routes under `/api/v1` with RBAC in `deps.py` and tests.

## 7. Adding curriculum units
Edit `packages/curriculum/g<N>.json` (unit id, Arabic title/lesson, objective types, assets within the registry, landmarks), restart the backend (rules re-seed idempotently), add a seed quest file in `services/backend-api/app/data/seed_quests/`, run pytest (`test_seed_quests_are_valid`).
