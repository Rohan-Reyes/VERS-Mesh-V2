"""
Apply the 3.0 s coincident-shaking earthquake consensus to m700's vers_system.py.

NOT applied automatically. On m700 (after copying eq_consensus.py next to vers_system.py):
    cd ~/vers_project
    python3 apply_eq_consensus.py            # dry run: shows what would change
    python3 apply_eq_consensus.py --write    # writes vers_system.py (backup: vers_system.py.bak-eq-<time>)
    sudo systemctl restart vers.service
Revert: copy the .bak file back and restart.

It replaces the 60-second earthquake bucket in on_message() with backend/eq_consensus.py. The exact text it
looks for was read from m700 on 2026-12-17; if the file has changed since, it stops without writing.
"""
import shutil
import sys
import time

PATH = "vers_system.py"

EDITS = [
    (
        "active_earthquake_nodes = {}\n",
        "active_earthquake_nodes = {}\nfrom eq_consensus import CONSENSUS as EQ_CONSENSUS  # 3.0 s coincident window, healthy-node quorum\n",
    ),
    (
        "        if is_earthquake:\n"
        "            active_earthquake_nodes[device_id] = current_time\n",
        "        eq_count, eq_healthy, eq_required = EQ_CONSENSUS.update(device_id, bool(is_earthquake), current_time)\n"
        "        active_earthquake_nodes = dict(EQ_CONSENSUS.shaking)  # kept for anything that still reads it\n",
    ),
    (
        "        stale_nodes = [did for did, ts in active_earthquake_nodes.items() if current_time - ts > 60]\n"
        "        for did in stale_nodes:\n"
        "            del active_earthquake_nodes[did]\n",
        "",
    ),
    (
        "        eq_count = len(active_earthquake_nodes)\n",
        "",
    ),
    (
        "            if eq_count >= 3:\n",
        "            if eq_count >= eq_required:\n",
    ),
]


def main():
    src = open(PATH, encoding="utf-8").read()
    out = src
    for i, (old, new) in enumerate(EDITS, 1):
        n = out.count(old)
        if n != 1:
            print("edit %d: expected exactly 1 match, found %d — file changed, nothing written" % (i, n))
            sys.exit(1)
        out = out.replace(old, new)
        print("edit %d: ok" % i)
    if "--write" not in sys.argv:
        print("dry run only; re-run with --write")
        return
    bak = "%s.bak-eq-%s" % (PATH, time.strftime("%Y%m%d%H%M%S"))
    shutil.copy2(PATH, bak)
    compile(out, PATH, "exec")
    open(PATH, "w", encoding="utf-8").write(out)
    print("written; backup at", bak)


if __name__ == "__main__":
    main()
