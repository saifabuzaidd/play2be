"""Self-cleaning live E2E: temp uvicorn + temp PLAY2BE_DATA_DIR (try/finally), portal browser check, authenticated Godot e2e.
Run: python tools/live_e2e.py   (needs network access for loopback)"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
PORT = 8019
BASE = f"http://127.0.0.1:{PORT}"
GODOT = r"C:\1OTHER\2SAIF\ENGINEERING SOFTWARES\Godot\Godot_v4.7.2-stable_win64_console.exe"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
ADMIN_PW = "Live-Admin-Pass-2026!"
DB = ROOT / "services" / "backend-api" / "data" / "play2be.db"
EXPECTED = "C71DA3EA030EB7D11AC952AC42C52A756A81AA600E10CF0775714F9DE3710452"


def H(token):
    return {"Authorization": f"Bearer {token}"}


def main():
    tmp = Path(tempfile.mkdtemp(prefix="p2b_live_"))
    env = dict(os.environ, PLAY2BE_DATA_DIR=str(tmp), SUPER_ADMIN_PASSWORD=ADMIN_PW, PYTHONIOENCODING="utf-8",
               PLAY2BE_ACCESS_CODE_PEPPER="live-pepper-0123456789abcdef0123456789", PLAY2BE_DEVICE_SECRET="live-device-secret-0123456789abcdef0123")
    py = str(ROOT / ".work" / "tools" / "python312" / "python.exe")
    server = None
    result = {}
    try:
        server = subprocess.Popen([py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)], cwd=str(ROOT / "services" / "backend-api"),
                                  env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        c = httpx.Client(base_url=BASE, timeout=60)
        for _ in range(60):
            try:
                if c.get("/api/health").status_code == 200:
                    break
            except Exception:
                time.sleep(0.5)
        U = uuid.uuid4().hex[:6]
        steps = []
        result["steps"] = steps
        def step(name, ok, detail=""):
            steps.append({"step": name, "ok": bool(ok), "detail": str(detail)[:160]})
            print(("PASS " if ok else "FAIL ") + name, flush=True)
            return bool(ok)
        # --- Super-Admin ---
        r = c.post("/api/v1/super-admin/login", json={"password": ADMIN_PW})
        step("super-admin login", r.status_code == 200, r.status_code)
        admin = H(r.json()["access_token"])
        step("GET /plans", c.get("/api/v1/plans").status_code == 200)
        step("GET /worlds", c.get("/api/v1/worlds").status_code == 200)
        step("GET /super-admin/ai/usage", c.get("/api/v1/super-admin/ai/usage", headers=admin).status_code == 200)
        # --- Principal ---
        r = c.post("/api/v1/schools/signup", json={"school_name": "مدرسة E2E", "governorate": "القاهرة", "city": "مدينة نصر", "school_type": "government",
                                                   "principal_name": "مدير", "login_name": f"p_{U}", "password": "Principal-Pass-2026!"})
        step("school signup", r.status_code in (200, 201), r.status_code)
        su = r.json()
        pr = H(c.post("/api/v1/auth/principal/login", json={"login_name": f"p_{U}", "password": "Principal-Pass-2026!"}).json()["access_token"])
        step("principal login + GET /school/entitlements", c.get("/api/v1/school/entitlements", headers=pr).status_code == 200)
        rooms = []
        for nm in ("4/1", "4/2"):
            rr = c.post("/api/v1/school/classrooms", headers=pr, json={"name": nm, "grade_id": "g4", "subject_id": "sci", "section": "A"})
            step(f"create g4 classroom {nm}", rr.status_code in (200, 201), rr.status_code)
            rooms.append(rr.json())
        c1, c1_code = rooms[0]["classroom"]["classroom_id"], rooms[0]["class_code"]
        c2 = rooms[1]["classroom"]["classroom_id"]
        rt = c.post("/api/v1/school/invites/rotate", headers=pr, json={"kind": "TCH"}).json()
        rp = c.post("/api/v1/school/invites/rotate", headers=pr, json={"kind": "PAR"}).json()
        tch_code = rt.get("code") or rt.get("invite_code"); par_code = rp.get("code") or rp.get("invite_code")
        step("rotate TCH- / PAR- invite codes", str(tch_code).startswith("TCH-") and str(par_code).startswith("PAR-"))
        # --- Teacher ---
        r = c.post("/api/v1/auth/teacher/register", json={"invite_code": tch_code, "display_name": "معلم", "login_name": f"t_{U}", "password": "Teacher-Pass-2026!"})
        step("teacher register with TCH-", r.status_code in (200, 202), r.status_code)
        tid = c.get("/api/v1/school/pending-teachers", headers=pr).json()["teachers"][0]["teacher_id"]
        step("principal approves teacher on both classrooms", c.post(f"/api/v1/school/teachers/{tid}/approve", headers=pr, json={"classroom_ids": [c1, c2]}).status_code == 200)
        tc = H(c.post("/api/v1/auth/teacher/login", json={"login_name": f"t_{U}", "password": "Teacher-Pass-2026!"}).json()["access_token"])
        step("teacher login", "Authorization" in tc)
        def synth(grade, variant):
            rr = c.post("/api/v1/quest/synthesize", headers=tc, json={"grade_id": grade, "subject_id": "sci", "variant": variant})
            return rr
        qa = synth("g4", 0); qb = synth("g4", 1)
        step("synthesize g4 quest_a / quest_b", qa.status_code == 200 and qb.status_code == 200, f"{qa.status_code}/{qb.status_code}")
        quest_a, quest_b = qa.json()["quest"]["quest_id"], qb.json()["quest"]["quest_id"]
        step("quest_a != quest_b", quest_a != quest_b)
        for q in (quest_a, quest_b):
            g = c.get(f"/api/v1/quest/{q}", headers=tc)
            step(f"storyboard review fields {q}", g.status_code == 200 and "review" in g.json())
            step(f"approve {q}", c.post(f"/api/v1/quest/{q}/approve", headers=tc).status_code == 200)
            step(f"assign {q} to classroom_1", c.post(f"/api/v1/quest/{q}/assign", headers=tc, json={"classroom_ids": [c1], "make_global_active": False}).status_code == 200)
        # other classroom quest: distinct unit variant
        qx = None
        for v in range(2, 12):
            cand = synth("g4", v)
            if cand.status_code == 200 and cand.json()["quest"]["quest_id"] not in (quest_a, quest_b):
                qx = cand.json()["quest"]["quest_id"]; break
        step("synthesize third g4 quest_other", qx is not None)
        step("approve quest_other", c.post(f"/api/v1/quest/{qx}/approve", headers=tc).status_code == 200)
        step("assign quest_other to classroom_2 only", c.post(f"/api/v1/quest/{qx}/assign", headers=tc, json={"classroom_ids": [c2], "make_global_active": False}).status_code == 200)
        g5 = synth("g5", 0)
        step("synthesize g5 quest", g5.status_code == 200, g5.status_code)
        qg5_doc = g5.json()["quest"]
        qg5_doc["quest_id"] = qg5_doc["quest_id"] + "_g4_mismatch_probe"
        rr = c.post("/api/v1/quest?subject_id=sci&grade_id=g4", headers=tc, json=qg5_doc)
        step("g5 quest rejected by g4 curriculum (422)", rr.status_code == 422, f"{rr.status_code} {rr.text[:180]}")
        stu = c.post(f"/api/v1/school/classrooms/{c1}/students", headers=tc, json={"display_name": "طالب E2E"}).json()
        code, pin = stu["access_code"], stu["pin"]
        step("student credentials P2B- + 4-digit PIN", code.startswith("P2B-") and len(pin) == 4, code)
        lab = c.post(f"/api/v1/school/classrooms/{c1}/lab-sessions", headers=tc, json={})
        step("lab session 6-digit PIN", lab.status_code in (200, 201) and len(str(lab.json().get("pin", ""))) == 6, lab.status_code)
        result["quests"] = {"a": quest_a, "b": quest_b, "other": qx}
        sessions = {"super_admin": {"role": "super_admin", "token": admin["Authorization"][7:], "extra": {}},
                    "principal": {"role": "principal", "token": pr["Authorization"][7:], "extra": {}},
                    "teacher": {"role": "teacher", "token": tc["Authorization"][7:], "extra": {}}}
        sf = tmp / "sessions.json"; sf.write_text(json.dumps(sessions), encoding="utf-8")
        # 1. browser
        b = subprocess.run([r"C:\Program Files\nodejs\node.exe", str(ROOT / "tools" / "browser_check.js"), EDGE, BASE, str(sf)], capture_output=True, text=True, timeout=150)
        try:
            browser = json.loads(b.stdout.strip().splitlines()[-1])
        except Exception:
            browser = {"fatal": (b.stdout + b.stderr)[-500:]}
        result["browser"] = browser
        # 2. godot
        g = subprocess.run([GODOT, "--headless", "--path", str(ROOT / "apps" / "godot-client"), "--quit-after", "2400", "--", "--autotest", f"--api={BASE}",
                            f"--student-code={code}", f"--student-pin={pin}", f"--quest-id={quest_a}", f"--second-quest-id={quest_b}", f"--excluded-quest-id={qx}", f"--staff-token={tc['Authorization'][7:]}"],
                           capture_output=True, text=True, timeout=150, encoding="utf-8", errors="replace")
        lines = [l for l in g.stdout.splitlines() if "E2E:" in l]
        (ROOT / ".work" / "godot_e2e.txt").write_text("\n".join(lines), encoding="utf-8")
        m = re.search(r"RESULT passed=(\d+) failed=(\d+)(.*)", "\n".join(lines))
        result["godot"] = {"passed": int(m.group(1)), "failed": int(m.group(2)), "detail": m.group(3)[:600]} if m else {"fatal": "\n".join(lines[-5:])}
        step("godot e2e 0 failed", result["godot"].get("failed") == 0 and result["godot"].get("passed", 0) > 0, result["godot"])
        # --- Guardian (after student played) ---
        r = c.post("/api/v1/auth/parent/register", json={"parent_code": par_code, "class_code": c1_code, "student_code": code, "display_name": "ولي أمر", "login_name": f"g_{U}", "password": "Guardian-Pass-2026!"})
        step("guardian register with PAR- + P2B-", r.status_code in (200, 201, 202), r.status_code)
        gid = c.get("/api/v1/school/pending-guardians", headers=pr).json()["guardians"][0]["guardian_id"]
        step("principal approves guardian", c.post(f"/api/v1/school/guardians/{gid}/decision", headers=pr, json={"approve": True}).status_code == 200)
        gl = c.post("/api/v1/auth/guardian/login", json={"login_name": f"g_{U}", "password": "Guardian-Pass-2026!"})
        step("guardian login", gl.status_code == 200)
        ch = c.get("/api/v1/guardian/children", headers=H(gl.json()["access_token"]))
        step("guardian sees child + skills/history", ch.status_code == 200 and len(ch.json().get("children", [])) >= 1, ch.text[:140])
        result["all_steps_ok"] = all(x["ok"] for x in steps)
    finally:
        if server:
            server.terminate()
            try:
                server.wait(10)
            except Exception:
                server.kill()
        shutil.rmtree(tmp, ignore_errors=True)
        result["temp_dir_removed"] = not tmp.exists()
        result["db_sha256"] = hashlib.sha256(DB.read_bytes()).hexdigest().upper()
        result["db_unchanged"] = result["db_sha256"] == EXPECTED
        (ROOT / ".work" / "live_e2e.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False)[:3500])


if __name__ == "__main__":
    main()
