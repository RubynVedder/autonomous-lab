"""Phase 8 – eigenes AppArmor-Profil: Härtungsfeld + fail-safe Auflösung (ohne Docker)."""
import pytest

from autonomous_lab.sandbox.hardening import HardeningProfile
from autonomous_lab.sandbox.manager import SandboxError, SandboxManager


# ---------------- Härtungsprofil ----------------
def test_default_is_docker_default():
    kw = HardeningProfile().docker_kwargs(name="x", image="i", network="n", labels={})
    assert "apparmor=docker-default" in kw["security_opt"]


def test_custom_profile_in_security_opt():
    p = HardeningProfile(apparmor="autonomous-lab-agent")
    kw = p.docker_kwargs(name="x", image="i", network="n", labels={})
    assert "apparmor=autonomous-lab-agent" in kw["security_opt"]


def test_invalid_profile_rejected():
    with pytest.raises(ValueError, match="AppArmor"):
        HardeningProfile(apparmor="irgendwas")


def test_verify_checks_profile_name():
    p = HardeningProfile(apparmor="autonomous-lab-agent")
    info = {"HostConfig": {}, "Config": {}, "AppArmorProfile": "docker-default"}
    assert any("AppArmor" in v for v in p.verify(info, set()))


# ---------------- Auflösung im Manager (fail-safe) ----------------
def _mgr(pref, usable):
    m = SandboxManager(events=None, client=object(), apparmor=pref)
    m._apparmor_usable = lambda: usable
    return m


def test_auto_uses_custom_when_loadable():
    assert _mgr("auto", True).apparmor_profile == "autonomous-lab-agent"


def test_auto_falls_back_to_default_when_not_loadable():
    assert _mgr("auto", False).apparmor_profile == "docker-default"


def test_explicit_default():
    assert _mgr("docker-default", True).apparmor_profile == "docker-default"


def test_forced_custom_without_profile_raises():
    with pytest.raises(SandboxError, match="nicht geladen"):
        _ = _mgr("autonomous-lab-agent", False).apparmor_profile
