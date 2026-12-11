# Play2Be – Manual QA Walkthrough / دليل الاختبار اليدوي

Scenario: a realistic Egyptian preparatory-school day, end to end (portal → backend → Godot client → telemetry).
السيناريو: يوم دراسي فعلي في مدرسة مصرية، من البوابة إلى اللعبة إلى التتبع.

> **Assumption / افتراض:** the original "approved lesson text" brief was not found in the workspace. The lesson below (metals vs. non-metals, from the project's own STEM seed content) is a stand-in. Replace it with the real approved text if you have it.

## 0. Safety rules / قواعد السلامة

- **Never touch `services/backend-api/data/play2be.db`.** All QA runs use a separate data dir through `PLAY2BE_DATA_DIR`.
- Do not add dummy logins or seed fake records anywhere except the throw-away QA data dir below. Delete that dir afterwards.
- Before and after QA, confirm the production DB hash is unchanged:
  `Get-FileHash services\backend-api\data\play2be.db -Algorithm SHA256`
  (baseline at the time of writing: `C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452`).

## 1. Launch / التشغيل

```powershell
cd C:\1OTHER\GODOT\Dev_Play2Be\services\backend-api
$env:PLAY2BE_DATA_DIR = "C:\1OTHER\GODOT\Dev_Play2Be\.work\qa_data"
New-Item -ItemType Directory -Force $env:PLAY2BE_DATA_DIR | Out-Null
& "C:\1OTHER\GODOT\Dev_Play2Be\.work\tools\python312\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Portal (served by the backend): open http://127.0.0.1:8000/ in a browser.

Godot client (second terminal):

```powershell
& "C:\1OTHER\2SAIF\ENGINEERING SOFTWARES\Godot\Godot_v4.7.2-stable_win64_console.exe" --path "C:\1OTHER\GODOT\Dev_Play2Be\apps\godot-client"
# optional override: add  -- --api=http://127.0.0.1:8000
```

The client reads `data/network_config.json` (one line). Confirm the portal's "إعداد الاتصال" shows `http://127.0.0.1:8000/api`.

## 2. Cast / الشخصيات

| Role | Name | Notes |
|---|---|---|
| Principal / مدير المدرسة | أ. محمود السيد | approves teachers, classes, and parent links |
| Teacher 1 | أ. هالة عبد الرحمن | علوم – الصف الخامس الابتدائي |
| Teacher 2 | أ. كريم فتحي | رياضيات – الصف السادس الابتدائي |
| Student A | يوسف أحمد | Grade 5 (الصف الخامس الابتدائي) |
| Student B | مريم حسن | Grade 5 |
| Student C | عمر خالد | Grade 6 (الصف السادس الابتدائي) |
| Parent | م. أحمد يوسف (أب يوسف) | guardian of Student A (max 2 guardians per student) |

School: مدرسة النيل الابتدائية، القاهرة. Only the four v1.0 grades must appear in grade pickers.

## 3. Lesson text / نص الدرس المعتمد (stand-in)

> الفلزات مثل الحديد والنحاس والألمونيوم تلمع وتوصل الحرارة والكهرباء وتُطرق إلى صفائح. أما اللافلزات مثل الكبريت والكربون فهي باهتة وهشة وضعيفة التوصيل. نصنّف المواد بحسب خواصها.

Expected quest after AI/teacher authoring: a classification-style quest (e.g. `SORT_CLASSIFY` + `HARVEST`) using the canonical objective types only.

## 4. Steps and expected results / الخطوات

### A. Portal and approvals
1. Register the principal and the school. **Expect:** school created; no other schools or demo rows exist (fresh QA DB).
2. Register both teachers. **Expect:** teachers stay *pending* until the principal approves. Teacher cannot create classes before approval.
3. Principal approves both. **Expect:** a `TCH-` code (Crockford Base32 + checksum) exists for each; a code with one altered character is rejected.
4. Grade picker: **Expect exactly** الصف الرابع الابتدائي، الصف الخامس الابتدائي، الصف السادس الابتدائي، الصف الأول الإعدادي. No other grade.
5. Teacher 1 creates a Grade 5 class (علوم); Teacher 2 creates a Grade 6 class (رياضيات). **Expect:** `CLS-` class codes; principal approval gate respected.
6. Teacher 1 pastes the lesson text and generates a quest. **Expect:** schema-valid quest, only canonical types, landmark id from `landmarks.json`, opaque JSON stored by the backend. Approve and publish to the Grade 5 class.

### B. Students and parent
7. Create Students A, B (Grade 5) and C (Grade 6). **Expect:** each gets a `P2B-XXXX-XXXX-X` join code.
8. Parent registers with a `PAR-` code for Student A. **Expect:** link needs approval; a third guardian on one student is refused (max 2).

### C. Godot client
9. Launch the client. **Expect:** MainMenu appears, mouse visible. Press Play. **Expect:** the loading screen rotates Egyptian-Arabic STEM facts (about every 3.5 s; 15 facts) for ~3 s, then the world loads.
10. Join overlay – home mode: enter Student A's `P2B-` code, then a **4-digit** home PIN. **Expect:** PIN is bound to this device (SHA-256 of `OS.get_unique_id()`); entering a wrong checksum is rejected locally.
11. School lab mode (Student B, Student C on a lab PC): enter the code and the teacher's **6-digit** `lab_session_pin`. **Expect:** a 4-digit value is refused for the lab flow.
12. Join Student C (Grade 6) and confirm Grade 5 quests are not offered. **Expect:** only quests for the student's class appear in the story hub.
13. Select the published quest. **Expect:** menu releases, mouse captured (PLAYING), HUD shows quest card + hotbar + status only (under 15% of the screen).
14. Press **Esc**. **Expect:** tablet opens, tree paused, mouse visible. Press **Esc** again: tablet closes, mouse captured. Esc during loading or the main menu must not open the tablet.
15. Complete the objectives. **Expect:** victory panel, mouse visible; Esc state is consistent afterwards.
16. Fail path: let the time limit expire on a second attempt. **Expect:** fail panel, retry works.

### D. Telemetry and reporting
17. Wait up to 30 s without an active quest. **Expect:** the periodic telemetry flush happens (only when no quest is active and a token exists).
18. In the teacher portal open Class results. **Expect:** events for Students A–C with event names from `telemetry_schema.json`; the parent sees only Student A.

### E. Negative / zero-trust checks
19. Copy a student's PIN to another PC. **Expect:** rejected (device binding).
20. Stop the backend while playing. **Expect:** client stays playable offline, telemetry is retried later, no crash.
21. Wrong lab PIN 5 times. **Expect:** lockout or throttling per backend policy; report the exact behaviour you see.

## 5. Cleanup / التنظيف

```powershell
Remove-Item -Recurse -Force C:\1OTHER\GODOT\Dev_Play2Be\.work\qa_data
Get-FileHash C:\1OTHER\GODOT\Dev_Play2Be\services\backend-api\data\play2be.db -Algorithm SHA256   # must equal the baseline
```

## 6. Result sheet / نموذج النتيجة

| Step | Pass/Fail | Notes |
|---|---|---|
| 1–6 | | |
| 7–8 | | |
| 9–16 | | |
| 17–18 | | |
| 19–21 | | |

Known limitations: this guide was written but **not executed by a human yet**. Steps 19–21 describe the intended policy; record the real behaviour.


## Manual Windows Export (Godot 4.7.2)
1. Open pps/godot-client in the Godot 4.7.2 editor; install Windows export templates via Editor -> Manage Export Templates (one time).
2. Project -> Export... -> Add Windows Desktop; confirm *.json is in the resources filter (already in export_presets.cfg).
3. Export Project to dist/client/Play2Be_Client_Win64/Play2Be.exe (untick Debug).
4. Beside the exe create
etwork_config.json (one line with the school server URL) and an empty custom_audio/ folder for optional school audio.
5. Zip the folder as the file served by GET /api/v1/client-download, then launch the exe and run the QA scenario above.
