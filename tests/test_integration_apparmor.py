"""Phase 8 – eigenes AppArmor-Profil, echter Test (übersprungen, solange nicht installiert).

Nach `sudo scripts/apparmor/install.sh`:  .venv/bin/pytest -m integration -k apparmor
"""
import secrets

import docker
import pytest

from autonomous_lab.db import init_db, make_engine, make_sessionmaker
from autonomous_lab.events import EventStore
from autonomous_lab.sandbox.hardening import HardeningProfile
from autonomous_lab.sandbox.manager import TOOLS_IMAGE, SandboxManager

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def dclient():
    try:
        c = docker.from_env()
        c.ping()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Docker nicht erreichbar: {e}")
    return c


@pytest.fixture
def mgr(dclient):
    e = make_engine("sqlite://")
    init_db(e)
    m = SandboxManager(EventStore(make_sessionmaker(e)), client=dclient, runtime="runc",
                       apparmor="autonomous-lab-agent")
    m.ensure_images()
    if not m._apparmor_usable():
        pytest.skip("Profil 'autonomous-lab-agent' nicht geladen – sudo scripts/apparmor/install.sh")
    return m


@pytest.fixture
def net(mgr):
    tag = secrets.token_hex(3)
    n = mgr._network(f"al-sim-aa{tag}", f"alzc-aa{tag}", internal=True, labels={"al.zone": "sim-test"})
    yield n
    n.reload()
    for cid in (n.attrs.get("Containers") or {}):
        try:
            mgr.docker.containers.get(cid).remove(force=True)
        except docker.errors.NotFound:
            pass
    n.remove()


def test_container_runs_under_custom_profile(mgr, net):
    assert mgr.apparmor_profile == "autonomous-lab-agent"
    c = mgr.start_container(name=f"{net.name}-aa", image=TOOLS_IMAGE, network=net,
                            profile=HardeningProfile(), labels={"al.zone": "sim-test"})
    try:
        # docker inspect bestätigt das Profil, und die Rückprüfung des Härtungsprofils ist sauber.
        assert c.attrs["AppArmorProfile"] == "autonomous-lab-agent"
        assert HardeningProfile(apparmor="autonomous-lab-agent").verify(c.attrs, {net.name}) == []
        # Im Container: Profil aktiv, /work beschreibbar, Werkzeuge startfähig.
        assert b"autonomous-lab-agent" in c.exec_run("cat /proc/self/attr/current").output
        assert c.exec_run("sh -c 'echo ok > /work/f && cat /work/f'").output.strip() == b"ok"
        assert c.exec_run("nmap --version").exit_code == 0
    finally:
        c.remove(force=True)
