"""Full HTTP lifecycle against a running server: python lifecycle.py http://127.0.0.1:8019 <admin_password>"""
import hashlib
import uuid
import json
import sys

import httpx

base, admin_pw = sys.argv[1], sys.argv[2]
verbose = len(sys.argv) > 3
c = httpx.Client(base_url=base, timeout=60)
results = []
U = uuid.uuid4().hex[:6]


def step(name, ok, info=""):
    ok = bool(ok)
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name, str(info)[:300] if (verbose or not ok) else "")


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


def show(label, r):
    if verbose:
        print("   >>", label, r.status_code, json.dumps(r.json(), ensure_ascii=False)[:700])


for path in ("/", "/css/styles.css", "/js/app.js", "/js/api.js", "/js/roles/principal.js", "/js/roles/teacher.js", "/js/roles/parent.js", "/js/roles/super_admin.js"):
    step(f"GET {path}", c.get(path).status_code == 200)
step("GET /api/v1/plans", c.get("/api/v1/plans").status_code == 200)
step("GET /api/v1/client-download", c.get("/api/v1/client-download").status_code == 200)

r = c.post("/api/v1/super-admin/login", json={"password": admin_pw}); admin = H(r.json()["access_token"]); step("super-admin login", r.status_code == 200)
step("super-admin overview", c.get("/api/v1/super-admin/overview", headers=admin).status_code == 200)

r = c.post("/api/v1/schools/signup", json={"school_name": "مدرسة الإطلاق", "governorate": "القاهرة", "city": "مدينة نصر", "school_type": "government",
                                            "principal_name": "أ. سيف", "login_name": f"lp_{U}", "password": "Principal-Pass-2026!"}); show("signup", r)
step("school signup", r.status_code == 201)
r = c.post("/api/v1/auth/principal/login", json={"login_name": f"lp_{U}", "password": "Principal-Pass-2026!"}); show("principal login", r)
pr = H(r.json()["access_token"]); step("principal login", r.status_code == 200)
r = c.get("/api/v1/school/entitlements", headers=pr); show("entitlements", r)
r = c.post("/api/v1/school/invites/rotate", headers=pr, json={"kind": "TCH"}); show("rotate", r)
tch_code = r.json().get("code") or r.json().get("invite_code"); step("rotate TCH invite", r.status_code == 200 and str(tch_code).startswith("TCH-"), tch_code)

r = c.post("/api/v1/auth/teacher/register", json={"invite_code": tch_code, "display_name": "أ. منى", "login_name": f"lt_{U}", "password": "Teacher-Pass-2026!"}); show("teacher reg", r)
step("teacher register", r.status_code in (200, 201, 202))
r = c.get("/api/v1/school/pending-teachers", headers=pr); show("pending", r)
teacher_id = r.json()["teachers"][0]["teacher_id"]
r = c.post("/api/v1/school/classrooms", headers=pr, json={"name": "4/1", "grade_id": "g4", "subject_id": "sci", "section": "A"}); show("classroom", r)
step("create classroom", r.status_code == 201)
class_code = r.json().get("class_code"); cls = r.json().get("classroom", r.json()); class_id = cls["classroom_id"]
r = c.post(f"/api/v1/school/teachers/{teacher_id}/approve", headers=pr, json={"classroom_ids": [class_id]}); step("approve teacher", r.status_code == 200, r.text)
r = c.post("/api/v1/auth/teacher/login", json={"login_name": f"lt_{U}", "password": "Teacher-Pass-2026!"}); tc = H(r.json()["access_token"]); step("teacher login", r.status_code == 200)

r = c.post("/api/v1/quest/synthesize", headers=tc, json={"grade_id": "g4", "subject_id": "sci"}); show("synth", r)
step("parametric quest (no AI)", r.status_code == 200)
quest_id = r.json()["quest"]["quest_id"]
r = c.post("/api/v1/quest/generate", headers=tc, json={"lesson_text": "الفلزات توصل الكهرباء", "grade_id": "g4", "subject_id": "sci"})
step("AI generate without provider key -> 503 (graceful)", r.status_code == 503, r.text)
r = c.get(f"/api/v1/quest/{quest_id}", headers=tc); step("storyboard fetch", r.status_code == 200)
r = c.post(f"/api/v1/quest/{quest_id}/approve", headers=tc); step("approve quest", r.status_code == 200, r.text)
r = c.post(f"/api/v1/quest/{quest_id}/assign", headers=tc, json={"classroom_ids": [class_id], "make_global_active": False}); step("assign quest", r.status_code == 200, r.text)

r = c.post(f"/api/v1/school/classrooms/{class_id}/students", headers=tc, json={"display_name": "أحمد"}); show("student", r)
step("issue student", r.status_code == 201)
stu = r.json(); student = stu.get("student", stu); student_id = student["student_id"]
access = stu.get("access_code") or student.get("access_code"); pin = stu.get("pin") or student.get("pin")
fp = hashlib.sha256(b"life-device").hexdigest()
r = c.post("/api/v1/student/login", json={"access_code": access, "pin": pin, "device_fingerprint": fp}); show("student login", r)
step("student home login", r.status_code == 200, r.text); st = H(r.json()["access_token"])

r = c.post(f"/api/v1/school/classrooms/{class_id}/lab-sessions", headers=tc, json={}); show("lab", r)
lab = r.json(); lab_pin = lab.get("lab_pin") or lab.get("pin") or (lab.get("lab_session") or {}).get("lab_pin")
step("lab session 6-digit PIN", r.status_code == 201 and len(str(lab_pin)) == 6, lab_pin)

r = c.get("/api/v1/student/quests", headers=st); step("student quests", r.status_code == 200); show("squests", r)
events = [{"event_type": "objective_completed", "quest_id": quest_id, "payload": {"objective_id": "step_1_discover_sign", "errors": 0}}, {"event_type": "quest_completed", "quest_id": quest_id, "payload": {"errors": 0, "hints_used": 0}}]
r = c.post("/api/v1/student/telemetry", headers=st, json={"events": events}); step("student telemetry", r.status_code == 200, r.text)
r = c.get(f"/api/v1/school/classrooms/{class_id}/skills", headers=tc); show("skills", r)
step("teacher radar + heatmap", r.status_code == 200 and len(r.json()["axes"]) == 5 and r.json()["heatmap"], r.text[:200])

r = c.post("/api/v1/school/invites/rotate", headers=pr, json={"kind": "PAR"}); par = r.json().get("code") or r.json().get("invite_code"); step("rotate PAR invite", str(par).startswith("PAR-"))
step("CLS class code issued", str(class_code).startswith("CLS-"), class_code)
r = c.post(f"/api/v1/school/students/{student_id}/credentials", headers=tc); show("cred", r)
r = c.post(f"/api/v1/school/students/{student_id}/reset-device", headers=pr); step("principal device reset", r.status_code == 200, r.text)
r = c.get("/api/v1/super-admin/ai/usage", headers=admin); step("ai usage ledger", r.status_code == 200)
print(f"LIFECYCLE passed={sum(results)} failed={len(results) - sum(results)}")
sys.exit(0 if all(results) else 1)
