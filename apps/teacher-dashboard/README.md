# Play2Be teacher / parent portal

A static, dependency-free portal (`index.html`, `logo/`, `avatars/`) served by the backend at `GET /` (http://127.0.0.1:8000/). It talks only to the same-origin FastAPI API; the Gemini key never reaches the browser.

What it does:

- Classroom setup: create a class from the seeded grade/subject catalog, add a roster, and share the generated join code with students. The roster can be filtered by class.
- Lesson → draft: send lesson text to `POST /api/quests/generate`; generated quests are validated and stored as drafts. Gemini is called only by the server and never by the game.
- Level 2 review: inspect a quest JSON document, edit its title, concept, story text and difficulty, and save the edits before approval.
- Approval and assignment: approve a reviewed quest for selected classrooms through `POST /api/quests/{id}/assign`. The teacher may separately opt into making it the global quest for unassigned devices. Joined students receive their assigned campaign from the game hub.
- Device linking: link an opaque anonymous game UUID to a roster student. Names and roster records remain teacher-side; PII-like telemetry identifiers are rejected by the API.
- Talent map and activity: show the five-skill radar and recent events from telemetry-derived scores. If the API is unavailable, the portal shows an explicit error instead of fabricating a baseline score.

Opening `index.html` directly from disk is not supported; run the backend (see `services/backend-api/README.md`).
