"""Sync packages/contracts/*.json -> apps/godot-client/data/contracts/ (byte-identical). Use --check to verify only."""
import sys, shutil, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "packages" / "contracts"
DST = ROOT / "apps" / "godot-client" / "data" / "contracts"
FILES = ["prefab_registry.json", "landmarks.json", "capabilities_manifest.json", "quest_schema.json", "telemetry_schema.json", "dlc_manifest.json", "audio_manifest.json"]
def main(check=False):
    DST.mkdir(parents=True, exist_ok=True); bad = []
    for f in FILES:
        s, d = SRC / f, DST / f
        if not s.exists(): bad.append("missing source " + f); continue
        if check:
            if not d.exists() or d.read_bytes() != s.read_bytes(): bad.append("drift " + f)
        else: shutil.copyfile(s, d)
    for b in bad: print("ERROR:", b)
    print("contracts", "check" if check else "sync", "FAILED" if bad else "OK")
    return 1 if bad else 0
if __name__ == "__main__": sys.exit(main("--check" in sys.argv))
