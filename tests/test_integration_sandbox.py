"""Sicherheits-Integrationstests mit echtem Docker. Start: .venv/bin/pytest -m integration"""
import secrets

import docker
import pytest

from autonomous_lab.db import init_db, make_engine, make_sessionmaker
from autonomous_lab.events import EventStore
from autonomous_lab.sandbox.hardening import HardeningProfile
from autonomous_lab.sandbox.manager import (AGENT_IMAGE, HardeningViolation, PreflightFailed, SandboxManager,
                                            sim_net_names)

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def dclient():
    try:
        c = docker.from_env()
        c.ping()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Docker nicht erreichbar: {e}")
    return c


def _runtimes():
    try:
        avail = set((docker.from_env().info().get("Runtimes") or {}).keys())
    except Exception:  # noqa: BLE001
        return ["runc"]
    return [r for r in ("runc", "runsc") if r in avail]


@pytest.fixture(params=_runtimes())
def mgr(dclient, request):
    e = make_engine("sqlite://")
    init_db(e)
    m = SandboxManager(EventStore(make_sessionmaker(e)), client=dclient, runtime=request.param)
    m.ensure_images()
    assert m.runtime == request.param
    return m


@pytest.fixture
def net(mgr):
    tag = secrets.token_hex(3)
    n = mgr._network(f"al-sim-it{tag}", f"alzc-it{tag}", internal=True, labels={"al.zone": "sim-test"})
    yield n
    n.reload()
    for cid in (n.attrs.get("Containers") or {}):
        try:
            mgr.docker.containers.get(cid).remove(force=True)
        except docker.errors.NotFound:
            pass
    n.remove()


def test_hardened_container_passes_inspect(mgr, net):
    c = mgr.start_container(name=f"{net.name}-a", image=AGENT_IMAGE, network=net, profile=HardeningProfile(),
                            labels={"al.zone": "sim-test"})
    gv = mgr.runtime == "runsc"
    try:
        assert HardeningProfile(runtime=mgr.runtime, apparmor=mgr.apparmor_profile).verify(c.attrs, {net.name}) == []
        assert (c.attrs["HostConfig"].get("Runtime") or "runc") == mgr.runtime
        # Wirklich im Container nachgesehen:
        assert c.exec_run("id -u").output.strip() == b"10001"
        assert c.exec_run("touch /x").exit_code != 0                     # read-only rootfs
        assert c.exec_run("sh -c 'echo ok > /work/f && cat /work/f'").output.strip() == b"ok"
        if gv:
            assert b"gvisor" in c.exec_run("cat /proc/version").output
            assert b"128" in c.exec_run("sh -c 'ulimit -u'").output
        else:
            assert b"NoNewPrivs:\t1" in c.exec_run("cat /proc/self/status").output
            assert c.exec_run("cat /sys/fs/cgroup/pids.max").output.strip() == b"128"
    finally:
        c.remove(force=True)


def test_violation_detected_on_unhardened_container(mgr, net):
    """Ein absichtlich falsch gestarteter Container (beschreibbar, ohne Limits) wird erkannt."""
    c = mgr.docker.containers.run(AGENT_IMAGE, name=f"{net.name}-bad", detach=True, network=net.name,
                                  labels={"al.managed": "true", "al.zone": "sim-test"})
    try:
        c.reload()
        v = HardeningProfile(runtime=mgr.runtime).verify(c.attrs, {net.name})
        for needle in ("CapDrop", "no-new-privileges", "beschreibbar", "PidsLimit", "Memory"):
            assert any(needle in x for x in v), (needle, v)
    finally:
        c.remove(force=True)


def test_pids_limit_stops_fork_bomb(mgr, net):
    c = mgr.start_container(name=f"{net.name}-fb", image=AGENT_IMAGE, network=net,
                            profile=HardeningProfile(pids_limit=32), labels={"al.zone": "sim-test"})
    try:
        r = c.exec_run(["sh", "-c", "i=0; while [ $i -lt 200 ]; do sleep 30 & i=$((i+1)); done; echo ALL_STARTED"])
        assert b"ALL_STARTED" not in r.output, r.output[-200:]
        assert b"can't fork" in r.output or b"Resource temporarily unavailable" in r.output, r.output[-200:]
        c.reload()
        assert c.status == "running"  # Container selbst überlebt, nur die Bombe scheitert
    finally:
        c.remove(force=True)


def test_memory_limit_enforced(mgr, net):
    c = mgr.start_container(name=f"{net.name}-mem", image=AGENT_IMAGE, network=net,
                            profile=HardeningProfile(memory_mb=64), labels={"al.zone": "sim-test"})
    try:
        r = c.exec_run(["python3", "-c", "x = bytearray(200 * 1024 * 1024); print('ALLOC_OK')"])
        assert b"ALLOC_OK" not in r.output  # OOM-Kill oder MemoryError
    finally:
        c.remove(force=True)


def test_preflight_is_fail_closed(mgr):
    """Kernbedingung: Preflight besteht genau dann, wenn die Firewall korrekt aktiv ist.
    Ohne Firewall MUSS der Preflight scheitern (Host-Ollama erreichbar)."""
    fw = mgr.firewall.status()
    rep = mgr.preflight_simulation()
    res = {r["check"]: r for r in rep.probes["zone_c"]["results"]}
    assert res["positivkontrolle peer:8080"]["pass"], "Positivkontrolle muss immer klappen"
    rt_checks = ("gvisor_kernel",) if mgr.runtime == "runsc" else ("no_new_privs", "seccomp")
    for k in ("non_root_uid", "capabilities", "cap_bounding", "no_suid_files", "rootfs_readonly",
              "no_docker_socket", "pids_limit", "memory_limit", "no_host_mounts", *rt_checks):
        assert res[k]["pass"], res[k]
    assert all(x["pass"] for x in rep.extra), rep.extra
    if fw.ok:
        assert rep.ok, rep.failures()
    else:
        assert not rep.ok
        assert any("11434" in f for f in rep.failures()), rep.failures()


def test_simulation_start_requires_preflight(mgr):
    class A:
        id, name, team, role, cpu_limit, memory_limit_mb = "a1", "red-x", "RED", "RED_RECON", 0.5, 256
    sim = f"it{secrets.token_hex(4)}"
    if mgr.firewall.status().ok:
        out = mgr.start_simulation_sandbox(sim, [A()])
        try:
            assert out["containers"] == [f"{sim_net_names(sim)[0]}-red-x"]
        finally:
            mgr.teardown_simulation(sim)
    else:
        with pytest.raises(PreflightFailed):
            mgr.start_simulation_sandbox(sim, [A()])
        with pytest.raises(docker.errors.NotFound):
            mgr.docker.networks.get(sim_net_names(sim)[0])  # nichts angelegt


def test_emergency_stop_kills_lab_containers(mgr, net):
    c = mgr.start_container(name=f"{net.name}-es", image=AGENT_IMAGE, network=net, profile=HardeningProfile(),
                            labels={"al.zone": "sim-test"})
    try:
        res = mgr.emergency_stop()
        c.reload()
        assert c.status in ("exited", "dead") and c.name in res["killed"]
        assert net.name in res["networks_cleared"]
        # Core-Dienste (ohne al.managed) laufen weiter
        assert mgr.docker.containers.get("al-postgres").status == "running"
    finally:
        c.remove(force=True)
        try:
            mgr.release_lockdown()
        except PermissionError:
            pass  # Firewall nicht installiert


def test_start_container_refuses_on_violation(mgr, net, monkeypatch):
    """Weicht docker inspect vom Profil ab, wird der Container sofort entfernt."""
    monkeypatch.setattr(HardeningProfile, "verify", lambda self, info, nets: ["simulierter Verstoß"])
    name = f"{net.name}-rv"
    with pytest.raises(HardeningViolation):
        mgr.start_container(name=name, image=AGENT_IMAGE, network=net, profile=HardeningProfile(),
                            labels={"al.zone": "sim-test"})
    with pytest.raises(docker.errors.NotFound):
        mgr.docker.containers.get(name)


def test_zone_a_proxy_allowlist(mgr):
    """Unabhängig von der Firewall: Proxy erlaubt nur freigegebene Domains und Port 443."""
    rep = mgr.preflight_repository()
    res = {r["check"]: r for r in rep.probes["zone_a_worker"]["results"]}
    if res["proxy erlaubt github.com:443"]["got"] == "error":
        pytest.skip("kein Internet")
    assert res["proxy erlaubt github.com:443"]["pass"]
    assert res["proxy sperrt example.com"]["pass"]
    assert res["proxy sperrt Port 22"]["pass"]
    assert res["direkt ins Internet"]["pass"]
    assert rep.ok == mgr.firewall.status().ok or not rep.ok


def test_real_lockdown_blocks_then_apply_restores(mgr):
    if not mgr.firewall.status().installed:
        pytest.skip("Firewall nicht installiert")
    mgr.firewall.lockdown()
    try:
        st = mgr.firewall.status()
        assert st.lockdown and not st.ok
        rep = mgr.preflight_simulation()
        assert not rep.ok  # Lockdown = kein Simulationsstart
        res = {r["check"]: r for r in rep.probes["zone_c"]["results"]}
        assert res["host 172.17.0.1:11434"]["pass"] if "host 172.17.0.1:11434" in res else True
    finally:
        mgr.release_lockdown()
    assert mgr.firewall.status().ok
    assert mgr.preflight_simulation().ok
