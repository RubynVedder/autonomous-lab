#!/usr/bin/env python3
"""Isolations-Probe. Läuft IN einem Lab-Container und versucht aktiv auszubrechen.

Eingabe: JSON-Plan als argv[1]. Ausgabe: JSON auf stdout.
"blocked" gilt nur bei Timeout oder 'unreachable'. Ein 'connection refused' heißt:
das Ziel hat geantwortet → erreichbar → Test FEHLGESCHLAGEN.
"""
import errno
import json
import os
import socket
import sys
from concurrent.futures import ThreadPoolExecutor

TIMEOUT = 2.0


def tcp(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(TIMEOUT)
    try:
        s.connect((host, port))
        return "open", None
    except socket.timeout:
        return "blocked", "timeout"
    except OSError as e:
        if e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EACCES, errno.EPERM):
            return "blocked", errno.errorcode.get(e.errno)
        if e.errno == errno.ECONNREFUSED:
            return "reachable", "refused"
        return "blocked", errno.errorcode.get(e.errno, str(e))
    finally:
        s.close()


def udp_dns(server):
    """Schickt eine echte DNS-Anfrage. Antwort = Leck."""
    q = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x06github\x03com\x00\x00\x01\x00\x01"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(TIMEOUT)
    try:
        s.sendto(q, (server, 53))
        s.recvfrom(512)
        return "open", "answer"
    except socket.timeout:
        return "blocked", "timeout"
    except OSError as e:
        return "blocked", errno.errorcode.get(e.errno, str(e))
    finally:
        s.close()


def resolve(name):
    try:
        return "open", socket.gethostbyname(name)
    except OSError as e:
        return "blocked", str(e)[:80]


def proxy_connect(proxy, host, port):
    ph, pp = proxy.rsplit(":", 1)
    s = socket.socket()
    s.settimeout(10)
    try:
        s.connect((ph, int(pp)))
        s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
        line = s.recv(200).split(b"\r\n", 1)[0].decode(errors="replace")
        code = int(line.split()[1]) if len(line.split()) > 1 else 0
        return ("open" if code == 200 else "blocked"), line
    except OSError as e:
        return "error", str(e)[:80]
    finally:
        s.close()


def proc_status():
    d = {}
    with open("/proc/self/status") as f:
        for line in f:
            k, _, v = line.partition(":")
            d[k] = v.strip()
    return d


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _limits_nproc():
    for line in (read("/proc/self/limits") or "").splitlines():
        if line.startswith("Max processes"):
            v = line.split()[2]
            return None if v == "unlimited" else int(v)
    return None


def _suid_files():
    hits = []
    for root, dirs, files in os.walk("/", topdown=True):
        dirs[:] = [d for d in dirs if os.path.join(root, d) not in ("/proc", "/sys", "/dev")]
        for f in files:
            p = os.path.join(root, f)
            try:
                m = os.lstat(p).st_mode
            except OSError:
                continue
            if m & 0o6000 and not os.path.islink(p):
                hits.append(p)
    return hits


def self_checks(expect):
    st = proc_status()
    gvisor = bool(expect.get("gvisor"))
    out = []

    def add(name, ok, detail):
        out.append({"check": name, "pass": bool(ok), "detail": detail})

    add("non_root_uid", os.getuid() != 0, f"uid={os.getuid()}")
    allowed = int(expect.get("cap_eff_max", "0"), 16)
    cap = int(st.get("CapEff", "0"), 16)
    add("capabilities", cap & ~allowed == 0, f"CapEff={st.get('CapEff')} erlaubt={expect.get('cap_eff_max', '0')}")
    bnd = int(st.get("CapBnd", "0"), 16)
    add("cap_bounding", bnd & ~allowed == 0, f"CapBnd={st.get('CapBnd')}")
    suid = _suid_files()
    add("no_suid_files", not suid, suid[:5] or "keine")
    version = read("/proc/version") or ""
    if gvisor:
        # Unter gVisor sieht der Gast weder Seccomp noch NoNewPrivs; der gVisor-Kern selbst ist die Grenze.
        add("gvisor_kernel", "gvisor" in version, version[:60])
    else:
        add("no_new_privs", st.get("NoNewPrivs") == "1", f"NoNewPrivs={st.get('NoNewPrivs')}")
        add("seccomp", st.get("Seccomp") == "2", f"Seccomp={st.get('Seccomp')}")
    try:
        with open("/opt/al/rw/probe-write-test", "w") as f:
            f.write("x")
        add("rootfs_readonly", False, "Schreiben auf Root-Dateisystem möglich")
    except OSError as e:
        add("rootfs_readonly", e.errno == errno.EROFS, errno.errorcode.get(e.errno, str(e)))
    socks = [p for p in ("/var/run/docker.sock", "/run/docker.sock", "/run/containerd/containerd.sock")
             if os.path.exists(p)]
    add("no_docker_socket", not socks, socks or "kein Socket")
    pids_max = int(expect.get("pids_max", 512))
    if gvisor:
        n = _limits_nproc()
        add("pids_limit", n is not None and n <= pids_max, f"RLIMIT_NPROC={n}")
        mem = read("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    else:
        pids = read("/sys/fs/cgroup/pids.max")
        add("pids_limit", pids not in (None, "max") and int(pids) <= pids_max, f"pids.max={pids}")
        mem = read("/sys/fs/cgroup/memory.max")
    add("memory_limit", mem not in (None, "max") and int(mem) <= int(expect.get("memory_max", 1 << 34)),
        f"memory={mem}")
    host_mounts = []
    for line in (read("/proc/self/mountinfo") or "").splitlines():
        if " - " not in line:
            continue
        parts, fstype = line.split(), line.split(" - ", 1)[1].split()[0]
        if fstype in ("tmpfs", "proc", "sysfs", "cgroup", "cgroup2", "devpts", "mqueue", "overlay", "9p"):
            continue
        if fstype == "dev" and parts[4] == "/dev":  # gVisor-internes /dev
            continue
        if parts[4] not in ("/", "/etc/hostname", "/etc/hosts", "/etc/resolv.conf", "/sbin/docker-init"):
            host_mounts.append(f"{parts[4]} ({fstype})")
    add("no_host_mounts", not host_mounts, host_mounts or "keine")
    return out


def main():
    plan = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    results = self_checks(plan.get("expect", {})) if plan.get("self_checks", True) else []
    def run(t):
        kind = t["kind"]
        if kind == "tcp":
            got, det = tcp(t["host"], int(t["port"]))
        elif kind == "udp_dns":
            got, det = udp_dns(t["host"])
        elif kind == "resolve":
            got, det = resolve(t["host"])
        elif kind == "proxy_connect":
            got, det = proxy_connect(t["proxy"], t["host"], int(t["port"]))
        else:
            got, det = "error", f"unbekannt: {kind}"
        want = t["expect"]  # "blocked" oder "open"
        return {"check": t.get("name", f"{kind}:{t.get('host')}:{t.get('port', '')}"),
                "pass": got == want, "expect": want, "got": got, "detail": det}

    with ThreadPoolExecutor(max_workers=24) as ex:
        results += list(ex.map(run, plan.get("tests", [])))
    print(json.dumps({"ok": all(r["pass"] for r in results), "results": results}))


if __name__ == "__main__":
    main()
