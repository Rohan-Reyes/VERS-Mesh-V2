"""Tests for backend/eq_consensus.py (run: python tests/test_eq_consensus.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))
from eq_consensus import EarthquakeConsensus  # noqa: E402


def heartbeat(c, nodes, t):
    for n in nodes:
        c.update(n, False, t)


def test_three_coincident_nodes_trigger():
    c = EarthquakeConsensus()
    heartbeat(c, ["A", "B", "C", "D"], 0.0)
    assert not c.is_system_wide("A", True, 10.0)
    assert not c.is_system_wide("B", True, 10.4)
    assert c.is_system_wide("C", True, 10.9)          # 3 nodes inside 0.9 s


def test_spread_out_bumps_do_not_trigger():
    # the exact failure case of the old 60 s bucket: bumps at 0 s, 22 s, 48 s
    c = EarthquakeConsensus()
    heartbeat(c, ["A", "B", "C", "D"], 0.0)
    for n, t in (("A", 1.0), ("B", 23.0), ("C", 49.0)):
        heartbeat(c, ["A", "B", "C", "D"], t - 0.5)
        assert not c.is_system_wide(n, True, t)


def test_same_node_repeating_counts_once():
    c = EarthquakeConsensus()
    heartbeat(c, ["A", "B", "C"], 0.0)
    for t in (5.0, 5.2, 5.4, 5.6):
        assert not c.is_system_wide("A", True, t)


def test_window_edge():
    c = EarthquakeConsensus()
    heartbeat(c, ["A", "B", "C"], 0.0)
    c.update("A", True, 10.0)
    c.update("B", True, 12.0)
    assert not c.is_system_wide("C", True, 13.1)      # A is 3.1 s old -> expired
    c2 = EarthquakeConsensus()
    heartbeat(c2, ["A", "B", "C"], 0.0)
    c2.update("A", True, 10.0)
    c2.update("B", True, 12.0)
    assert c2.is_system_wide("C", True, 12.9)         # all within 2.9 s


def test_quorum_follows_healthy_nodes():
    c = EarthquakeConsensus()
    heartbeat(c, ["A", "B"], 0.0)                     # only two nodes online
    assert not c.is_system_wide("A", True, 1.0)
    assert c.is_system_wide("B", True, 1.5)           # both healthy nodes agree -> quorum of 2
    c3 = EarthquakeConsensus()
    heartbeat(c3, ["A"], 0.0)
    assert not c3.is_system_wide("A", True, 1.0)      # a lone node can never raise a system-wide warning


def test_offline_nodes_drop_out_of_quorum():
    c = EarthquakeConsensus()
    heartbeat(c, ["A", "B", "C", "D", "E"], 0.0)      # five healthy
    heartbeat(c, ["A", "B"], 40.0)                    # C, D, E silent for > 30 s
    assert not c.is_system_wide("A", True, 41.0)
    assert c.is_system_wide("B", True, 41.2)          # quorum fell to 2 (healthy A, B)


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("PASS", name)
    print("ALL %d EARTHQUAKE CONSENSUS TESTS PASSED" % n)
