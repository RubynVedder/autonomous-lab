"""Phase 4 – Repository-Manager: Allowlist + auditierte Zustandsmaschine."""
import pytest

from autonomous_lab.domain import EventType
from autonomous_lab.repository import Conflict, RepoError, RepositoryManager, parse_url


@pytest.fixture
def repos(sm, events):
    return RepositoryManager(sm, events)


@pytest.mark.parametrize("url", [
    "http://github.com/x/y",            # kein https
    "https://evil.com/x/y",             # nicht auf Allowlist
    "https://gitlab.com/x/y",
    "ftp://github.com/x/y",
])
def test_bad_urls_rejected(url):
    with pytest.raises(RepoError):
        parse_url(url)


def test_allowlisted_url_parsed():
    p = parse_url("https://github.com/nmap/nmap.git")
    assert p.host == "github.com" and p.name == "nmap"


def test_discover_and_duplicate(repos):
    c = repos.discover("https://github.com/nmap/nmap")
    assert c.state == "DISCOVERED" and c.name == "nmap"
    with pytest.raises(Conflict):
        repos.discover("https://github.com/nmap/nmap")


def test_full_pipeline_to_installed(repos):
    c = repos.discover("https://github.com/nmap/nmap")
    repos.mark_fetched(c.id)
    repos.record_scan(c.id, {"verdict": "clean", "scanner": "trivy"})
    repos.approve(c.id, "sieht gut aus")
    final = repos.install(c.id)
    assert final.state == "INSTALLED"


def test_illegal_transition_blocked(repos):
    c = repos.discover("https://github.com/nmap/nmap")
    with pytest.raises(Conflict):
        repos.approve(c.id)          # ohne FETCHED/SCANNED nicht erlaubt


def test_rejected_is_terminal(repos):
    c = repos.discover("https://github.com/nmap/nmap")
    repos.reject(c.id, "nicht benötigt")
    with pytest.raises(Conflict):
        repos.mark_fetched(c.id)


def test_pipeline_emits_audit_events(repos, events):
    c = repos.discover("https://github.com/nmap/nmap")
    repos.reject(c.id, "x")
    actions = {e.action for e in events.list(type=EventType.POLICY_DECISION.value)}
    assert "repo.discovered" in actions and "repo.rejected" in actions
