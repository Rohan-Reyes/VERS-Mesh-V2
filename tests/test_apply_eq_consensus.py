"""Checks backend/apply_eq_consensus.py against a fixture of m700's on_message() earthquake block
(read from m700 on 2026-12-17), then executes the patched block with the consensus module."""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "backend")

FIXTURE = '''import time
last_alert_time = {}
EVENTS = []

active_earthquake_nodes = {}

def on_message(device_id, is_earthquake, current_time, emergencies, risk_score=0):
    global active_earthquake_nodes
    if True:
        if is_earthquake:
            active_earthquake_nodes[device_id] = current_time

        # Clean up old earthquake signals (older than 60s)
        stale_nodes = [did for did, ts in active_earthquake_nodes.items() if current_time - ts > 60]
        for did in stale_nodes:
            del active_earthquake_nodes[did]

        eq_count = len(active_earthquake_nodes)
        is_earthquake_local = False

        if is_earthquake:
            if eq_count >= 3:
                risk_score = max(risk_score, 100)
                EVENTS.append(("SYSTEM", device_id, current_time))
            else:
                risk_score = max(risk_score, 51)
                is_earthquake_local = True
    return risk_score
'''


def main():
    tmp = tempfile.mkdtemp()
    try:
        with open(os.path.join(tmp, "vers_system.py"), "w", encoding="utf-8") as f:
            f.write(FIXTURE)
        shutil.copy(os.path.join(BACKEND, "eq_consensus.py"), tmp)
        shutil.copy(os.path.join(BACKEND, "apply_eq_consensus.py"), tmp)
        dry = subprocess.run([sys.executable, "apply_eq_consensus.py"], cwd=tmp, capture_output=True, text=True)
        assert dry.returncode == 0 and "dry run" in dry.stdout, dry.stdout + dry.stderr
        wr = subprocess.run([sys.executable, "apply_eq_consensus.py", "--write"], cwd=tmp, capture_output=True, text=True)
        assert wr.returncode == 0 and "written" in wr.stdout, wr.stdout + wr.stderr
        assert any(n.startswith("vers_system.py.bak-eq-") for n in os.listdir(tmp))
        # a second run must refuse (file no longer matches)
        again = subprocess.run([sys.executable, "apply_eq_consensus.py"], cwd=tmp, capture_output=True, text=True)
        assert again.returncode == 1, again.stdout
        sys.path.insert(0, tmp)
        import vers_system as vs  # noqa: E402
        for n in "ABCD":
            vs.on_message(n, False, 0.0, [])
        # old failure case: bumps 22 s apart must NOT trigger
        for n, t in (("A", 1.0), ("B", 23.0), ("C", 49.0)):
            for m in "ABCD":
                vs.on_message(m, False, t - 0.5, [])
            vs.on_message(n, True, t, [])
        assert vs.EVENTS == [], vs.EVENTS
        # coincident shaking within 1 s MUST trigger
        for m in "ABCD":
            vs.on_message(m, False, 99.5, [])
        for n, t in (("A", 100.0), ("B", 100.3), ("C", 100.8)):
            vs.on_message(n, True, t, [])
        assert vs.EVENTS and vs.EVENTS[-1][0] == "SYSTEM", vs.EVENTS
        print("apply_eq_consensus: dry run, write, backup, refusal and patched behaviour all OK")
    finally:
        sys.path[:] = [p for p in sys.path if p != tmp]
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
