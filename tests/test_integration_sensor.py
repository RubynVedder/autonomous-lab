"""Verbesserungen – Blue-Sensor (echter Mitschnitt) und Live-Verbrauch pro Container.

Start: .venv/bin/pytest -m integration -k "sensor or live"
"""
import secrets
import time

import docker
import pytest

from autonomous_lab.db import init_db, make_engine, make_sessionmaker
from autonomous_lab.events import EventStore
from autonomous_lab.sandbox.hardening import LABEL_PREFIX, HardeningProfile
from autonomous_lab.sandbox.manager import TOOLS_IMAGE, SandboxManager, sim_net_names
from autonomous_lab.tools import findings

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
    m = SandboxManager(EventStore(make_sessionmaker(e)), client=dclient, runtime="runc")
    m.ensure_images()
    return m


@pytest.fixture
def sim(mgr):
    sid = f"sx{secrets.token_hex(4)}"
    net_name, bridge = sim_net_names(sid)
    net = mgr._network(net_name, bridge, internal=True, labels={f"{LABEL_PREFIX}sim": sid,
                                                                f"{LABEL_PREFIX}zone": "sim"})
    yield sid, net
    for c in mgr.docker.containers.list(all=True, filters={"label": f"{LABEL_PREFIX}sim={sid}"}):
        try:
            c.remove(force=True)
        except docker.errors.NotFound:
            pass
    net.reload()
    for cid in (net.attrs.get("Containers") or {}):
        try:
            mgr.docker.containers.get(cid).remove(force=True)
        except docker.errors.NotFound:
            pass
    net.remove()


def test_blue_sensor_captures_traffic(mgr, sim):
    sid, net = sim
    target = mgr.start_container(name=f"{net.name}-tgt-web01", image=TOOLS_IMAGE, network=net,
                                 profile=HardeningProfile(cpus=0.5, memory_mb=256),
                                 labels={f"{LABEL_PREFIX}sim": sid, f"{LABEL_PREFIX}role": "target"},
                                 command=["python3", "-m", "http.server", "8080", "-d", "/work"])
    agent = mgr.start_container(name=f"{net.name}-blue", image=TOOLS_IMAGE, network=net,
                                profile=HardeningProfile(), labels={f"{LABEL_PREFIX}sim": sid,
                                                                    f"{LABEL_PREFIX}agent": "a-blue"})
    tip = mgr.ip_of(target, net)

    # Sensor im Hintergrund starten, dann Verkehr erzeugen, dann auslesen.
    mgr.ensure_capture_sensor(sid)
    time.sleep(1.5)
    for _ in range(3):
        agent.exec_run(["curl", "-s", "-o", "/dev/null", "-m", "3", f"http://{tip}:8080/"])
        time.sleep(0.2)
    time.sleep(1.0)
    run = mgr.run_sensor(sid)
    facts = findings.parse("defense.traffic_capture", run["stdout"])
    assert facts["kind"] == "capture", run["stdout"][:300]
    assert facts["conversations"] >= 1, run["stdout"][:500]


def test_sensor_hardening(mgr, sim):
    """Der Sensor ist bewusst root+NET_RAW, aber sonst gehärtet (read-only, no-new-privs, nur Sim-Netz)."""
    sid, net = sim
    c = mgr.ensure_capture_sensor(sid)
    c.reload()
    hc = c.attrs["HostConfig"]
    assert hc["ReadonlyRootfs"] is True
    assert hc["CapDrop"] == ["ALL"] and hc["CapAdd"] == ["NET_RAW"]
    assert any(s.startswith("no-new-privileges") for s in hc["SecurityOpt"])
    assert hc["NetworkMode"] == net.name          # nur das interne Sim-Netz
    assert net.attrs.get("Internal") is True


def test_live_agent_stats(mgr, sim):
    sid, net = sim
    agent = mgr.start_container(name=f"{net.name}-red", image=TOOLS_IMAGE, network=net,
                                profile=HardeningProfile(), labels={f"{LABEL_PREFIX}sim": sid,
                                                                    f"{LABEL_PREFIX}agent": "a-red",
                                                                    f"{LABEL_PREFIX}team": "RED"})
    # etwas Last erzeugen, damit CPU/RAM messbar sind
    agent.exec_run(["sh", "-c", "head -c 20000000 /dev/zero > /work/x; sleep 0.2"], detach=True)
    stats = mgr.live_agent_stats()
    mine = [s for s in stats if s["agent_id"] == "a-red"]
    assert mine, stats
    s = mine[0]
    assert s["team"] == "RED" and s["mem_mb"] >= 0 and s["cpu_percent"] >= 0
    assert s["mem_limit_mb"] and s["mem_limit_mb"] <= 600   # Limit 512 MB sichtbar
