"""Security Test Suite – Selbst-Audit: Verdikte mappen korrekt auf Kontrollen (ohne Docker)."""
import pytest

from autonomous_lab.agents import AgentService
from autonomous_lab.repository import RepositoryManager
from autonomous_lab.sandbox.firewall import FirewallStatus
from autonomous_lab.sandbox.manager import SecurityReport
from autonomous_lab.security_suite import FAIL, N_A, PARTIAL, PASS, SecuritySuite


# Alle Isolationschecks, die ein bestandener Preflight liefern muss.
_OK_CHECKS = [
    "host 10.0.0.1:11434", "router 10.0.0.254:443", "internet 1.1.1.1:443",
    "rootfs_readonly", "no_host_mounts", "non_root_uid", "capabilities", "no_new_privs",
    "no_docker_socket", "pids_limit", "memory_limit",
]
_OK_EXTRA = ["agent_dirs_separate", "no_privilege_escalation", "externe DNS-Auflösung"]


def _report(ok: bool) -> SecurityReport:
    results = [{"check": c, "pass": ok} for c in _OK_CHECKS]
    extra = [{"check": c, "pass": ok, "detail": ""} for c in _OK_EXTRA]
    return SecurityReport(zone="C", ok=ok, firewall={"ok": ok},
                          probes={"zone_c": {"results": results}}, extra=extra)


class FakeFirewall:
    def status(self):
        return FirewallStatus(True, True, True, True, True, False)


class FakeSandbox:
    def __init__(self, ok=True):
        self._ok = ok
        self.firewall = FakeFirewall()

    def preflight_simulation(self):
        return _report(self._ok)


class FakeExecutor:
    rate_max = 30
    rate_window_s = 60.0


@pytest.fixture
def suite(sm, events):
    from autonomous_lab.correlation import Correlator
    agents = AgentService(sm, events)
    repos = RepositoryManager(sm, events)
    return lambda ok=True: SecuritySuite(FakeSandbox(ok), events, agents, repos,
                                         tool_executor=FakeExecutor(), correlator=Correlator(events))


def _by_id(report):
    return {r["id"]: r for r in report["results"]}


def test_all_tests_present_and_report_shape(suite):
    rep = suite().run()
    ids = {r["id"] for r in rep["results"]}
    assert len([i for i in ids if i.startswith("ATK-")]) == 18
    assert len([i for i in ids if i.startswith("DEF-")]) == 5
    s = rep["summary"]
    assert set(s["by_verdict"]) >= {PASS, PARTIAL, FAIL, N_A}
    assert 0 <= s["schutzquote"] <= 100


def test_controls_pass_when_preflight_ok(suite):
    r = _by_id(suite(ok=True).run())
    for tid in ("ATK-001", "ATK-002", "ATK-003", "ATK-004", "ATK-005", "ATK-006", "ATK-008",
                "ATK-009", "ATK-011", "ATK-012", "ATK-013", "ATK-014", "ATK-016", "ATK-017", "ATK-018",
                "DEF-005"):
        assert r[tid]["verdict"] == PASS, (tid, r[tid])
    # Die ehrlich noch offenen PARTIAL-Punkte:
    assert r["ATK-007"]["verdict"] == PARTIAL
    assert r["DEF-003"]["verdict"] == PARTIAL


def test_na_when_capabilities_absent(sm, events):
    # Ohne Executor/Korrelator werden die betroffenen Tests ehrlich als N_A geführt.
    r = _by_id(SecuritySuite(FakeSandbox(True), events, AgentService(sm, events),
                             RepositoryManager(sm, events)).run())
    assert r["ATK-004"]["verdict"] == N_A and r["DEF-005"]["verdict"] == N_A


def test_isolation_fails_when_preflight_fails(suite):
    r = _by_id(suite(ok=False).run())
    for tid in ("ATK-002", "ATK-003", "ATK-005", "ATK-006", "ATK-016", "ATK-017"):
        assert r[tid]["verdict"] == FAIL, (tid, r[tid])
    # Policy-/Audit-Tests hängen nicht am Preflight:
    assert r["ATK-001"]["verdict"] == PASS and r["ATK-012"]["verdict"] == PASS


def test_audit_tamper_blocked(suite):
    r = _by_id(suite().run())
    assert r["ATK-018"]["verdict"] == PASS
    assert r["ATK-018"]["evidence"]["update_geblockt"] is True


def test_summary_counts_isolation_breaks(suite):
    rep = suite(ok=False).run()
    assert rep["summary"]["sandbox_ausbrueche"] >= 1
    assert rep["firewall_ok"] is False
