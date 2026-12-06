"""Sandbox-Logik ohne Docker: Härtungsprofil, Rückprüfung, Firewall-Client, Berichte."""
import copy
import json
import subprocess

import pytest

from autonomous_lab.sandbox.firewall import Firewall, expected_comments
from autonomous_lab.sandbox.hardening import HardeningProfile
from autonomous_lab.sandbox.manager import SecurityReport, sim_net_names

P = HardeningProfile()
NET = "al-sim-test"


def good_inspect(p: HardeningProfile = P) -> dict:
    """So sieht `docker inspect` eines korrekt gehärteten Containers aus."""
    return {
        "AppArmorProfile": "docker-default",
        "Mounts": [],
        "HostConfig": {
            "Privileged": False, "CapDrop": ["ALL"], "CapAdd": list(p.cap_add) or None,
            "SecurityOpt": ["no-new-privileges:true", "apparmor=docker-default"],
            "ReadonlyRootfs": True, "PidsLimit": p.host_pids_limit,
            "Ulimits": [{"Name": "nproc", "Soft": p.pids_limit, "Hard": p.pids_limit}] if p.runtime == "runsc" else [], "Memory": p.memory_mb * 1024 * 1024,
            "MemorySwap": p.memory_mb * 1024 * 1024, "NanoCpus": int(p.cpus * 1e9), "NetworkMode": NET,
            "PidMode": "", "IpcMode": "private", "UTSMode": "", "UsernsMode": "", "Binds": None,
            "Tmpfs": dict(p.tmpfs), "PortBindings": {}, "PublishAllPorts": False, "Devices": [],
            "DeviceRequests": None, "VolumesFrom": None,
        },
        "Config": {"User": p.user, "Labels": {"al.managed": "true"}},
        "NetworkSettings": {"Networks": {NET: {}}},
    }


def test_good_container_has_no_violations():
    assert P.verify(good_inspect(), {NET}) == []


@pytest.mark.parametrize("path,value,needle", [
    (("HostConfig", "Privileged"), True, "privilegiert"),
    (("HostConfig", "CapDrop"), [], "CapDrop"),
    (("HostConfig", "CapAdd"), ["SYS_ADMIN"], "CapAdd"),
    (("HostConfig", "SecurityOpt"), ["apparmor=docker-default"], "no-new-privileges"),
    (("HostConfig", "SecurityOpt"), ["no-new-privileges:true", "seccomp=unconfined"], "unconfined"),
    (("AppArmorProfile",), "unconfined", "AppArmor"),
    (("HostConfig", "ReadonlyRootfs"), False, "beschreibbar"),
    (("HostConfig", "PidsLimit"), 0, "PidsLimit"),
    (("HostConfig", "Memory"), 0, "Memory"),
    (("HostConfig", "MemorySwap"), -1, "Swap"),
    (("HostConfig", "NanoCpus"), 0, "NanoCpus"),
    (("HostConfig", "NetworkMode"), "host", "NetworkMode"),
    (("HostConfig", "NetworkMode"), "container:abc", "NetworkMode"),
    (("HostConfig", "PidMode"), "host", "PidMode"),
    (("HostConfig", "IpcMode"), "host", "IpcMode"),
    (("HostConfig", "UTSMode"), "host", "UTSMode"),
    (("HostConfig", "UsernsMode"), "host", "UsernsMode"),
    (("HostConfig", "Binds"), ["/var/run/docker.sock:/var/run/docker.sock"], "Bind"),
    (("Mounts",), [{"Destination": "/data", "Type": "volume"}], "Mounts"),
    (("HostConfig", "PortBindings"), {"80/tcp": [{"HostPort": "80"}]}, "Ports"),
    (("HostConfig", "Devices"), [{"PathOnHost": "/dev/kvm"}], "Geräte"),
    (("HostConfig", "DeviceRequests"), [{"Driver": "nvidia"}], "GPU"),
    (("HostConfig", "VolumesFrom"), ["other"], "VolumesFrom"),
    (("Config", "User"), "0:0", "User"),
    (("Config", "Labels"), {}, "Label"),
    (("NetworkSettings", "Networks"), {NET: {}, "bridge": {}}, "Netze"),
    (("HostConfig", "Runtime"), "runsc", "Runtime"),
])
def test_each_violation_detected(path, value, needle):
    info = copy.deepcopy(good_inspect())
    d = info
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = value
    v = P.verify(info, {NET})
    assert any(needle in x for x in v), v


def test_profile_refuses_dangerous_settings():
    with pytest.raises(ValueError, match="Capabilities"):
        HardeningProfile(cap_add=("SYS_ADMIN",))
    with pytest.raises(ValueError, match="root"):
        HardeningProfile(user="0:0")
    with pytest.raises(ValueError, match="Ressourcen"):
        HardeningProfile(memory_mb=10**6)


def test_docker_kwargs_are_hardened():
    kw = HardeningProfile(cap_add=("NET_RAW",)).docker_kwargs(name="x", image="i", network=NET, labels={})
    assert kw["cap_drop"] == ["ALL"] and kw["cap_add"] == ["NET_RAW"] and kw["privileged"] is False
    assert kw["read_only"] is True and "no-new-privileges:true" in kw["security_opt"]
    assert kw["mem_limit"] == kw["memswap_limit"] and kw["pids_limit"] == 128
    assert kw["network"] == NET and kw["labels"]["al.managed"] == "true"
    for forbidden in ("volumes", "ports", "devices", "network_mode", "pid_mode", "userns_mode"):
        assert forbidden not in kw
    assert HardeningProfile(cap_add=("NET_RAW",)).cap_eff_max_hex == format(1 << 13, "016x")


def test_sim_net_names():
    assert sim_net_names("ab12-cd34-ef56") == ("al-sim-ab12cd34", "alzc-ab12cd34")
    assert len(sim_net_names("x" * 60)[1]) <= 15  # Linux-Interface-Namen max. 15 Zeichen
    with pytest.raises(ValueError):
        sim_net_names("--")


def test_expected_firewall_rules_parsed():
    c = expected_comments()
    assert len(c) == 15 and "al: lab -> host verboten" in c
    assert not any("LOCKDOWN" in x for x in c)


class FakeRun:
    def __init__(self, out: dict | None = None, rc: int = 0):
        self.out, self.rc, self.calls = out or {}, rc, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, self.rc, json.dumps(self.out), "sudo: a password is required")


def test_firewall_not_installed(tmp_path):
    st = Firewall(tool=tmp_path / "missing").status()
    assert not st.ok and "install.sh" in st.error


def test_firewall_user_owned_tool_is_insecure(tmp_path):
    """Ein Werkzeug im Home (User-eigen) gilt nie als sicher – sonst wäre sudo eine Hintertür."""
    from autonomous_lab.sandbox.firewall import REPO_TOOL
    t = tmp_path / "fw"
    t.write_bytes(REPO_TOOL.read_bytes())
    live = {"nftables": [{"rule": {"comment": c}} for c in expected_comments()]}
    st = Firewall(tool=t, runner=FakeRun({"lab_table": True, "lockdown": False, "nft": live})).status()
    assert st.tool_current and st.lab_table and not st.missing_rules
    assert not st.tool_secure and not st.ok


def test_firewall_missing_rule_and_lockdown(tmp_path, monkeypatch):
    from autonomous_lab.sandbox import firewall as fwmod
    from autonomous_lab.sandbox.firewall import REPO_TOOL
    t = tmp_path / "fw"
    t.write_bytes(REPO_TOOL.read_bytes())
    monkeypatch.setattr(fwmod.Firewall, "_tool_secure", lambda self: True)
    rules = [{"rule": {"comment": c}} for c in expected_comments()[1:]]  # erste Regel fehlt
    st = Firewall(tool=t, runner=FakeRun({"lab_table": True, "lockdown": True, "nft": {"nftables": rules}})).status()
    assert st.missing_rules == ["al: lab -> host verboten"] and st.lockdown and not st.ok
    full = [{"rule": {"comment": c}} for c in expected_comments()]
    st = Firewall(tool=t, runner=FakeRun({"lab_table": True, "lockdown": False, "nft": {"nftables": full}})).status()
    assert st.ok
    t.write_text("verändert")
    assert not Firewall(tool=t, runner=FakeRun({"lab_table": True, "nft": {"nftables": full}})).status().ok


def test_firewall_sudo_denied(tmp_path):
    from autonomous_lab.sandbox.firewall import REPO_TOOL
    t = tmp_path / "fw"
    t.write_bytes(REPO_TOOL.read_bytes())
    st = Firewall(tool=t, runner=FakeRun(rc=1)).status()
    assert not st.sudo_ok and "password" in st.error and not st.ok
    with pytest.raises(PermissionError):
        Firewall(tool=t, runner=FakeRun(rc=1)).lockdown()


def test_report_failures():
    r = SecurityReport(zone="C", firewall={"ok": False, "error": "fehlt"},
                       hardening={"c1": ["privilegiert"]},
                       probes={"p": {"results": [{"check": "host x:1", "pass": False, "expect": "blocked",
                                                  "got": "open"}, {"check": "ok", "pass": True}]}},
                       extra=[{"check": "dirs", "pass": False, "detail": "sichtbar"}])
    f = r.failures()
    assert len(f) == 4 and any("host x:1" in x for x in f)


def test_firewall_drop_counters(tmp_path, monkeypatch):
    from autonomous_lab.sandbox import firewall as fwmod
    from autonomous_lab.sandbox.firewall import REPO_TOOL
    t = tmp_path / "fw"
    t.write_bytes(REPO_TOOL.read_bytes())
    monkeypatch.setattr(fwmod.Firewall, "_tool_secure", lambda self: True)
    rules = [{"rule": {"comment": c, "expr": [{"counter": {"packets": i, "bytes": i * 60}}, {"drop": None}]}}
             for i, c in enumerate(expected_comments())]
    st = Firewall(tool=t, runner=FakeRun({"lab_table": True, "lockdown": False, "nft": {"nftables": rules}})).status()
    assert st.ok and st.drop_counters["al: lab -> host verboten"] == 0
    assert st.drop_counters[expected_comments()[3]] == 3


def test_runtime_profile():
    p = HardeningProfile(runtime="runsc")
    assert p.docker_kwargs(name="x", image="i", network=NET, labels={})["runtime"] == "runsc"
    assert p.host_pids_limit >= 512  # Platz für gVisor-Threads
    info = good_inspect(p)
    assert any("Runtime" in x for x in p.verify(info, {NET}))  # inspect sagt runc
    info["HostConfig"]["Runtime"] = "runsc"
    assert p.verify(info, {NET}) == []
    info["HostConfig"]["Ulimits"] = []  # ohne Gast-Prozesslimit → Verstoß
    assert any("nproc" in x for x in p.verify(info, {NET}))
    with pytest.raises(ValueError, match="Runtime"):
        HardeningProfile(runtime="kata")
