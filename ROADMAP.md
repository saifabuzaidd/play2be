# Play2Be Post-Launch Roadmap

Aligned with [ARCHITECTURE.md](ARCHITECTURE.md): contracts stay the single source of truth, teams ship independently.

## v1.1 - School Pilot Hardening and Telemetry Insights
- **Owner: Backend/DB, Portal.** Production monitoring (structured logs, `/api/health` alerts), automated nightly DB backup and restore drill.
- **Owner: Godot.** Keep `tests/e2e_runner.gd` authenticated (student code + PIN args) and run it in CI against a temp `PLAY2BE_DATA_DIR`; add a curriculum-compliant e2e quest fixture.
- **Owner: Portal.** Browser automation (Playwright) for the four role views; accessibility and tablet layout pass.
- **Owner: AI/Curriculum.** Enable the first production provider (Gemini or school-hosted Ollama), tune per-school monthly caps from `ai_usage_ledger`, add Arabic Socratic-hint quality review.
- **Insights.** Teacher misconception report (most-triggered `misconceptions_map` entries), per-unit mastery trend, CSV export for principals.
- **Release.** Signed Windows client export published through `GET /api/v1/client-download`.

## v1.2 - Coming-Soon Worlds and Advanced Analytics
- Activate the 3 `coming_soon` DLC worlds (playbook 6b): scenes in `worlds/`, `dlc_manifest.json`, landmarks in contracts, curriculum units, World Catalog switch to `active`.
- New mechanics only through the 15th-mechanic playbook (manifest + handler + Layer-1 builder).
- Advanced analytics: cohort comparison across classrooms, skill-radar history, parent weekly summary.
- Grade catalog extension beyond the four v1.0 grades through the `grade_levels` catalog.

## v2.0 - Multi-Region Scale and Mobile Companion
- Move to MySQL/PostgreSQL via `DATABASE_URL` with managed replicas; Docker Compose and infrastructure-as-code; per-region deployment and data residency.
- Shared rate limiting and breaker state (Redis) across API replicas; background job queue for AI generation.
- Mobile companion app for guardians (radar, quest history, approvals) on the same `/api/v1` RBAC.
- SSO for principals and teachers; audit-log export for Ministry/school compliance.
