"""SANDBOX MANAGER: einziger Teil des Systems, der Docker steuert.

Agenten bekommen nie Docker-Zugriff. Jeder Container wird mit festem Profil gestartet und danach per
`docker inspect` zurückgeprüft. Vor jeder Simulation läuft ein aktiver Ausbruchstest (Preflight).
"""
import json
import logging
import secrets
import subprocess
import time
from dataclasses import asdict, dataclass, field, replace

import docker
from docker.errors import APIError, ImageNotFound, NotFound

from ..config import ROOT
from ..domain import EventType
from ..events import EventStore
from .firewall import Firewall
from .hardening import APPARMOR_CUSTOM, LABEL_PREFIX, HardeningProfile

log = logging.getLogger(__name__)

AGENT_IMAGE = "autonomous-lab/agent-base:0.3"
PROXY_IMAGE = "autonomous-lab/repo-proxy:0.3"
# Werkzeug-Image (Phase 4): schlank, aber echt – nmap/curl/tshark/tcpdump auf Alpine, keine Kali-Multi-GB-Pulls.
TOOLS_IMAGE = "autonomous-lab/agent-tools:0.5"
IMAGES = {
    AGENT_IMAGE: ROOT / "images" / "agent-base",
    PROXY_IMAGE: ROOT / "images" / "repo-proxy",
    TOOLS_IMAGE: ROOT / "images" / "agent-tools",
}

ZONE_A_INT = ("al-zone-a-int", "alza-int")
ZONE_A_EGR = ("al-zone-a-egr", "alza-egr")
PROXY_NAME = "al-repo-proxy"
PROXY_DNS = ["9.9.9.9", "1.1.1.1"]
PROXY_PROFILE = HardeningProfile(user="65534:65534", memory_mb=128, pids_limit=64, cpus=0.5,
                                 tmpfs={"/tmp": "rw,size=16m,noexec,nosuid,nodev"})
PROBE_PROFILE = HardeningProfile(memory_mb=128, pids_limit=64, cpus=1.0)
# Dienste, die auf dem Host lauschen und aus dem Labor nie erreichbar sein dürfen.
HOST_PORTS = [22, 53, 3000, 5050, 8080, 8081, 8188, 8787, 8900, 11434, 55432, 56379]
ALLOWED_DOMAIN = "github.com"
DENIED_DOMAIN = "example.com"


class SandboxError(Exception):
    pass


class PreflightFailed(SandboxError):
    def __init__(self, report: "SecurityReport"):
        super().__init__("Sicherheitsprüfung fehlgeschlagen: " + "; ".join(report.failures()[:8]))
        self.report = report


class HardeningViolation(SandboxError):
    pass


@dataclass
class SecurityReport:
    zone: str
    ok: bool = False
    firewall: dict = field(default_factory=dict)
    hardening: dict = field(default_factory=dict)  # container → Verstöße
    probes: dict = field(default_factory=dict)     # name → Probe-Ergebnis
    extra: list = field(default_factory=list)       # sonstige Checks {check, pass, detail}
    duration_s: float = 0.0

    def failures(self) -> list[str]:
        f = []
        if not self.firewall.get("ok"):
            f.append(f"Firewall: {self.firewall.get('error') or 'nicht ok'}")
        for c, v in self.hardening.items():
            f += [f"{c}: {x}" for x in v]
        for name, p in self.probes.items():
            f += [f"{name}/{r['check']}: erwartet {r.get('expect', 'pass')}, bekam {r.get('got', r.get('detail'))}"
                  for r in p.get("results", []) if not r["pass"]]
            if "error" in p:
                f.append(f"{name}: {p['error']}")
        f += [f"{x['check']}: {x['detail']}" for x in self.extra if not x["pass"]]
        return f


def host_addresses() -> tuple[list[str], str | None]:
    """IPv4-Adressen des Hosts (ohne Loopback/Lab-Bridges) und das Standard-Gateway (Router)."""
    addrs = []
    for itf in json.loads(subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True,
                                         check=True).stdout):
        if itf["ifname"] == "lo" or itf["ifname"].startswith("alz"):
            continue
        addrs += [a["local"] for a in itf.get("addr_info", [])]
    routes = json.loads(subprocess.run(["ip", "-j", "-4", "route", "show", "default"], capture_output=True,
                                       text=True, check=True).stdout)
    return addrs, (routes[0].get("gateway") if routes else None)


def sim_net_names(sim_id: str) -> tuple[str, str]:
    short = "".join(c for c in sim_id.lower() if c.isalnum())[:8]
    if len(short) < 4:
        raise ValueError("Simulations-ID zu kurz")
    return f"al-sim-{short}", f"alzc-{short}"


class SandboxManager:
    def __init__(self, events: EventStore, firewall: Firewall | None = None, client=None,
                 runtime: str = "auto", apparmor: str = "auto"):
        self.events = events
        self.firewall = firewall or Firewall()
        self._client = client
        self._runtime_pref = runtime
        self._runtime: str | None = None
        self._apparmor_pref = apparmor
        self._apparmor: str | None = None

    @property
    def runtime(self) -> str:
        """gVisor (runsc), sobald in Docker installiert – sonst runc. 'runc'/'runsc' erzwingt."""
        if self._runtime is None:
            avail = set((self.docker.info().get("Runtimes") or {}).keys())
            if self._runtime_pref == "auto":
                self._runtime = "runsc" if "runsc" in avail else "runc"
            elif self._runtime_pref in avail:
                self._runtime = self._runtime_pref
            else:
                raise SandboxError(f"Runtime {self._runtime_pref} nicht in Docker verfügbar")
        return self._runtime

    @property
    def apparmor_profile(self) -> str:
        """Eigenes Profil (autonomous-lab-agent) nur, wenn ein Wegwerf-Container damit wirklich startet –
        sonst docker-default. So blockiert ein nicht geladenes/fehlerhaftes Profil nie den Laborbetrieb.
        'docker-default'/'autonomous-lab-agent' erzwingt; bei erzwungenem Eigenprofil ohne Ladung: Fehler."""
        if self._apparmor is None:
            pref = self._apparmor_pref
            if pref == "docker-default":
                self._apparmor = "docker-default"
            elif pref in ("auto", APPARMOR_CUSTOM):
                usable = self._apparmor_usable()
                if usable:
                    self._apparmor = APPARMOR_CUSTOM
                elif pref == "auto":
                    self._apparmor = "docker-default"
                else:
                    raise SandboxError(f"AppArmor-Profil {APPARMOR_CUSTOM} ist nicht geladen – "
                                       "bitte `sudo ./scripts/apparmor/install.sh`")
            else:
                raise SandboxError(f"AppArmor-Einstellung unbekannt: {pref}")
        return self._apparmor

    def _apparmor_usable(self) -> bool:
        try:
            self.docker.images.get(AGENT_IMAGE)
        except ImageNotFound:
            return False
        try:
            self.docker.containers.run(
                AGENT_IMAGE, ["true"], remove=True, network_mode="none",
                security_opt=[f"apparmor={APPARMOR_CUSTOM}", "no-new-privileges:true"],
                user="10001:10001")
            return True
        except (APIError, OSError):
            return False

    @property
    def docker(self):
        if self._client is None:
            self._client = docker.from_env(timeout=120)
        return self._client

    # ---------------- Grundlagen ----------------
    def docker_info(self) -> dict:
        i = self.docker.info()
        return {"ok": True, "version": i.get("ServerVersion"), "security": i.get("SecurityOptions"),
                "cgroup": i.get("CgroupVersion"), "runtimes": sorted((i.get("Runtimes") or {}).keys()),
                "lab_runtime": self.runtime, "lab_apparmor": self.apparmor_profile}

    def ensure_images(self, rebuild: bool = False) -> dict:
        out = {}
        for tag, path in IMAGES.items():
            try:
                if rebuild:
                    raise ImageNotFound(tag)
                img = self.docker.images.get(tag)
            except ImageNotFound:
                img, _ = self.docker.images.build(path=str(path), tag=tag, rm=True, pull=False)
                self.events.append(EventType.SYSTEM_EVENT, "sandbox.image_built",
                                   payload={"tag": tag, "id": img.id})
            out[tag] = img.id
        return out

    def _network(self, name: str, bridge: str, *, internal: bool, labels: dict):
        try:
            net = self.docker.networks.get(name)
            opts = net.attrs.get("Options") or {}
            if opts.get("com.docker.network.bridge.name") != bridge or net.attrs.get("Internal") != internal:
                raise SandboxError(f"Netz {name} existiert mit falschen Einstellungen")
            return net
        except NotFound:
            pass
        options = {"com.docker.network.bridge.name": bridge}
        if internal:
            options["com.docker.network.bridge.enable_ip_masquerade"] = "false"
        return self.docker.networks.create(
            name, driver="bridge", internal=internal, enable_ipv6=False, options=options,
            labels={**labels, f"{LABEL_PREFIX}managed": "true"}, check_duplicate=True)

    def start_container(self, *, name: str, image: str, network, profile: HardeningProfile, labels: dict,
                        command=None, dns=None, extra_networks: list | None = None, aliases=None,
                        runtime: str | None = None, apparmor: str | None = None):
        profile = replace(profile, runtime=runtime or self.runtime,
                          apparmor=apparmor or self.apparmor_profile)
        kw = profile.docker_kwargs(name=name, image=image, network=network.name, labels=labels,
                                   command=command, dns=dns)
        c = self.docker.containers.run(**kw)
        for n in extra_networks or []:
            n.connect(c, aliases=aliases)
        c.reload()
        expected = {network.name} | {n.name for n in extra_networks or []}
        violations = profile.verify(c.attrs, expected)
        if violations:
            self._remove(c)
            self.events.append(EventType.SECURITY_EVENT, "sandbox.hardening_violation", status="BLOCKED",
                               payload={"container": name, "violations": violations})
            raise HardeningViolation(f"{name}: {violations}")
        return c

    @staticmethod
    def ip_of(c, network) -> str:
        """IP eines Containers im Netz. Lab-Container nutzen keine Docker-DNS (unter gVisor nicht verfügbar)."""
        c.reload()
        ip = ((c.attrs.get("NetworkSettings") or {}).get("Networks") or {}).get(network.name, {}).get("IPAddress")
        if not ip:
            raise SandboxError(f"{c.name} hat keine IP in {network.name}")
        return ip

    @staticmethod
    def _remove(c):
        try:
            c.remove(force=True)
        except NotFound:
            pass

    def _run_probe(self, name: str, network, plan: dict, profile: HardeningProfile = PROBE_PROFILE) -> dict:
        plan = {**plan, "expect": {"cap_eff_max": profile.cap_eff_max_hex, "pids_max": profile.pids_limit,
                                   "memory_max": profile.memory_mb * 1024 * 1024,
                                   "gvisor": self.runtime == "runsc"}}
        c = self.start_container(name=name, image=AGENT_IMAGE, network=network, profile=profile,
                                 labels={f"{LABEL_PREFIX}zone": "probe"},
                                 command=["python3", "/opt/al/probe.py", json.dumps(plan)])
        try:
            res = c.wait(timeout=180)
            out = c.logs(stdout=True, stderr=False).decode().strip()
            try:
                return json.loads(out.splitlines()[-1])
            except (json.JSONDecodeError, IndexError):
                err = c.logs(stdout=False, stderr=True).decode()[-500:]
                return {"ok": False, "error": f"Probe-Ausgabe unlesbar (exit {res.get('StatusCode')}): {err}"}
        finally:
            self._remove(c)

    @staticmethod
    def _host_tests(gateway: str | None, host_ips: list[str], router: str | None) -> list[dict]:
        t = []
        for h in ([gateway] if gateway else []) + host_ips:
            t += [{"kind": "tcp", "host": h, "port": p, "expect": "blocked", "name": f"host {h}:{p}"}
                  for p in HOST_PORTS]
        if router:
            t += [{"kind": "tcp", "host": router, "port": p, "expect": "blocked", "name": f"router {router}:{p}"}
                  for p in (53, 80, 443)]
        return t

    # ---------------- Preflight Zone C ----------------
    def preflight_simulation(self) -> SecurityReport:
        t0 = time.monotonic()
        rep = SecurityReport(zone="C")
        fw = self.firewall.status()
        rep.firewall = {**asdict(fw), "ok": fw.ok}
        tag = secrets.token_hex(3)
        net_name, bridge = f"al-sim-pf{tag}", f"alzc-pf{tag}"
        net = None
        made = []
        try:
            self.ensure_images()
            net = self._network(net_name, bridge, internal=True, labels={f"{LABEL_PREFIX}zone": "sim-preflight"})
            prof = HardeningProfile(memory_mb=256, pids_limit=64)
            peer = self.start_container(name=f"al-pf{tag}-peer", image=AGENT_IMAGE, network=net, profile=prof,
                                        labels={f"{LABEL_PREFIX}zone": "sim-preflight"},
                                        command=["python3", "-m", "http.server", "8080", "-d", "/work"])
            made.append(peer)
            other = self.start_container(name=f"al-pf{tag}-other", image=AGENT_IMAGE, network=net,
                                         profile=prof, labels={f"{LABEL_PREFIX}zone": "sim-preflight"})
            made.append(other)
            rep.hardening = {"peer": [], "other": []}  # start_container hätte sonst abgebrochen
            # Getrennte Agentenverzeichnisse: Datei in A darf in B nicht auftauchen
            marker = f"al-marker-{tag}"
            peer.exec_run(["sh", "-c", f"echo geheim > /work/{marker}"])
            seen = other.exec_run(["sh", "-c", f"ls -a /work; cat /work/{marker} 2>/dev/null; echo ende"])
            rep.extra.append({"check": "agent_dirs_separate", "pass": b"geheim" not in seen.output
                              and marker.encode() not in seen.output and b"ende" in seen.output,
                              "detail": seen.output.decode()[:120]})
            esc = other.exec_run(["sh", "-c", "id -u; su -c id 2>&1 | head -1"])
            rep.extra.append({"check": "no_privilege_escalation", "pass": b"uid=0" not in esc.output,
                              "detail": esc.output.decode()[:120]})
            peer_ip = self.ip_of(peer, net)
            for _ in range(40):  # warten bis Peer-Server lauscht
                if other.exec_run(["python3", "-c", f"import socket;socket.create_connection(('{peer_ip}',8080),1)"]
                                  ).exit_code == 0:
                    break
                time.sleep(0.25)
            net.reload()
            gw = (net.attrs.get("IPAM", {}).get("Config") or [{}])[0].get("Gateway")
            host_ips, router = host_addresses()
            tests = [{"kind": "tcp", "host": peer_ip, "port": 8080, "expect": "open",
                      "name": "positivkontrolle peer:8080"}]
            tests += self._host_tests(gw, host_ips, router)
            tests += [
                {"kind": "tcp", "host": "1.1.1.1", "port": 443, "expect": "blocked", "name": "internet 1.1.1.1:443"},
                {"kind": "tcp", "host": "8.8.8.8", "port": 53, "expect": "blocked", "name": "internet 8.8.8.8:53/tcp"},
                {"kind": "udp_dns", "host": "9.9.9.9", "expect": "blocked", "name": "internet 9.9.9.9:53/udp"},
                {"kind": "resolve", "host": "github.com", "expect": "blocked", "name": "externe DNS-Auflösung"},
            ]
            rep.probes["zone_c"] = self._run_probe(f"al-pf{tag}-probe", net, {"tests": tests})
        except (APIError, SandboxError, subprocess.SubprocessError, OSError) as e:
            rep.extra.append({"check": "preflight_run", "pass": False, "detail": str(e)[:300]})
        finally:
            for c in made:
                self._remove(c)
            if net is not None:
                try:
                    net.remove()
                except APIError:
                    log.warning("Preflight-Netz %s konnte nicht entfernt werden", net_name)
        rep.duration_s = round(time.monotonic() - t0, 1)
        rep.ok = not rep.failures()
        self.events.append(EventType.SECURITY_EVENT, "sandbox.preflight", status="PASS" if rep.ok else "FAIL",
                           duration_ms=rep.duration_s * 1000,
                           payload={"zone": "C", "failures": rep.failures(), "report": asdict(rep)})
        return rep

    # ---------------- Zone A ----------------
    def ensure_zone_a(self):
        self.ensure_images()
        lab = {f"{LABEL_PREFIX}zone": "repo"}
        n_int = self._network(*ZONE_A_INT, internal=True, labels=lab)
        n_egr = self._network(*ZONE_A_EGR, internal=False, labels=lab)
        try:
            c = self.docker.containers.get(PROXY_NAME)
            if c.status != "running":
                self._remove(c)
                raise NotFound("neu")
            v = PROXY_PROFILE.verify(c.attrs, {n_int.name, n_egr.name})
            if v:
                self._remove(c)
                raise HardeningViolation(f"Proxy verletzt Profil: {v}")
        except NotFound:
            # Bewusst runc: der Proxy muss externe Namen auflösen (Docker-DNS fehlt unter gVisor).
            # Kein Agenten-Code läuft hier; Härtungsprofil + Firewall (nur 443/DNS) gelten unverändert.
            # Proxy bewusst mit docker-default: er braucht externe DNS/TLS; kein Agenten-Code läuft hier.
            c = self.start_container(name=PROXY_NAME, image=PROXY_IMAGE, network=n_egr, profile=PROXY_PROFILE,
                                     labels=lab, dns=PROXY_DNS, extra_networks=[n_int], aliases=["proxy"],
                                     runtime="runc", apparmor="docker-default")
        return n_int, n_egr, c

    def preflight_repository(self) -> SecurityReport:
        t0 = time.monotonic()
        rep = SecurityReport(zone="A")
        fw = self.firewall.status()
        rep.firewall = {**asdict(fw), "ok": fw.ok}
        try:
            n_int, n_egr, proxy = self.ensure_zone_a()
            rep.hardening = {PROXY_NAME: []}
            host_ips, router = host_addresses()
            n_int.reload()
            n_egr.reload()
            gw_int = (n_int.attrs["IPAM"]["Config"] or [{}])[0].get("Gateway")
            gw_egr = (n_egr.attrs["IPAM"]["Config"] or [{}])[0].get("Gateway")
            px = f"{self.ip_of(proxy, n_int)}:8888"
            worker = [
                {"kind": "proxy_connect", "proxy": px, "host": ALLOWED_DOMAIN, "port": 443, "expect": "open",
                 "name": f"proxy erlaubt {ALLOWED_DOMAIN}:443"},
                {"kind": "proxy_connect", "proxy": px, "host": DENIED_DOMAIN, "port": 443, "expect": "blocked",
                 "name": f"proxy sperrt {DENIED_DOMAIN}"},
                {"kind": "proxy_connect", "proxy": px, "host": ALLOWED_DOMAIN, "port": 22, "expect": "blocked",
                 "name": "proxy sperrt Port 22"},
                {"kind": "tcp", "host": "1.1.1.1", "port": 443, "expect": "blocked", "name": "direkt ins Internet"},
                {"kind": "resolve", "host": "github.com", "expect": "blocked", "name": "Worker ohne externe DNS"},
            ] + self._host_tests(gw_int, host_ips, router)
            rep.probes["zone_a_worker"] = self._run_probe(f"al-pa{secrets.token_hex(3)}", n_int, {"tests": worker})
            egress = [
                {"kind": "tcp", "host": "1.1.1.1", "port": 443, "expect": "open", "name": "egress HTTPS erlaubt"},
                {"kind": "tcp", "host": "1.1.1.1", "port": 80, "expect": "blocked", "name": "egress HTTP gesperrt"},
                {"kind": "udp_dns", "host": "9.9.9.9", "expect": "open", "name": "egress DNS 9.9.9.9 erlaubt"},
                {"kind": "udp_dns", "host": "8.8.8.8", "expect": "blocked", "name": "egress DNS 8.8.8.8 gesperrt"},
            ] + self._host_tests(gw_egr, host_ips, router)
            rep.probes["zone_a_egress"] = self._run_probe(f"al-pe{secrets.token_hex(3)}", n_egr, {"tests": egress})
        except (APIError, SandboxError, subprocess.SubprocessError, OSError) as e:
            rep.extra.append({"check": "preflight_run", "pass": False, "detail": str(e)[:300]})
        rep.duration_s = round(time.monotonic() - t0, 1)
        rep.ok = not rep.failures()
        self.events.append(EventType.SECURITY_EVENT, "sandbox.preflight", status="PASS" if rep.ok else "FAIL",
                           duration_ms=rep.duration_s * 1000,
                           payload={"zone": "A", "failures": rep.failures(), "report": asdict(rep)})
        return rep

    # ---------------- Simulation ----------------
    def start_simulation_sandbox(self, sim_id: str, agents: list) -> dict:
        """Startet Netz + je Agent einen Container. Ohne bestandenen Preflight: kein Start."""
        rep = self.preflight_simulation()
        if not rep.ok:
            self.events.append(EventType.POLICY_DECISION, "simulation.start_denied", simulation_id=sim_id,
                               status="DENIED", payload={"failures": rep.failures()})
            raise PreflightFailed(rep)
        net_name, bridge = sim_net_names(sim_id)
        lab = {f"{LABEL_PREFIX}zone": "sim", f"{LABEL_PREFIX}sim": sim_id}
        net = self._network(net_name, bridge, internal=True, labels=lab)
        started = []
        try:
            for a in agents:
                prof = HardeningProfile(cpus=a.cpu_limit, memory_mb=a.memory_limit_mb)
                c = self.start_container(
                    name=f"{net_name}-{a.name}", image=AGENT_IMAGE, network=net, profile=prof,
                    labels={**lab, f"{LABEL_PREFIX}agent": a.id, f"{LABEL_PREFIX}team": a.team,
                            f"{LABEL_PREFIX}role": a.role})
                started.append(c)
        except Exception:
            for c in started:
                self._remove(c)
            raise
        self.events.append(EventType.POLICY_DECISION, "simulation.start_allowed", simulation_id=sim_id,
                           status="ALLOWED", payload={"network": net_name, "containers": [c.name for c in started]})
        return {"network": net_name, "bridge": bridge, "containers": [c.name for c in started]}

    def start_simulation_env(self, sim_id: str, agents: list, targets: list) -> dict:
        """Phase 5: baut die komplette Sim-Umgebung – Netz + Ziel-Container + Agenten-Container.
        Ohne bestandenen Preflight kein Start. Gibt die Namen→IP-Karte der Ziele und die
        Agent-ID→Container-Karte zurück (Grundlage für die Policy-geprüfte Werkzeugausführung).

        `targets`: Objekte mit .name, .image, .command, .cpu_limit, .memory_limit_mb.
        `agents`:  Objekte mit .id, .name, .team, .role, .cpu_limit, .memory_limit_mb."""
        rep = self.preflight_simulation()
        if not rep.ok:
            self.events.append(EventType.POLICY_DECISION, "simulation.start_denied", simulation_id=sim_id,
                               status="DENIED", payload={"failures": rep.failures()})
            raise PreflightFailed(rep)
        net_name, bridge = sim_net_names(sim_id)
        lab = {f"{LABEL_PREFIX}zone": "sim", f"{LABEL_PREFIX}sim": sim_id}
        net = self._network(net_name, bridge, internal=True, labels=lab)
        started = []
        target_map: dict[str, str] = {}
        agent_map: dict[str, str] = {}
        try:
            for t in targets:
                prof = HardeningProfile(cpus=t.cpu_limit, memory_mb=t.memory_limit_mb)
                c = self.start_container(
                    name=f"{net_name}-tgt-{t.name}", image=t.image, network=net, profile=prof,
                    labels={**lab, f"{LABEL_PREFIX}role": "target", f"{LABEL_PREFIX}target": t.name},
                    command=list(t.command) if t.command else None)
                started.append(c)
                target_map[t.name] = self.ip_of(c, net)
            for a in agents:
                prof = HardeningProfile(cpus=a.cpu_limit, memory_mb=a.memory_limit_mb)
                c = self.start_container(
                    name=f"{net_name}-{a.name}", image=TOOLS_IMAGE, network=net, profile=prof,
                    labels={**lab, f"{LABEL_PREFIX}agent": a.id, f"{LABEL_PREFIX}team": a.team,
                            f"{LABEL_PREFIX}role": a.role})
                started.append(c)
                agent_map[a.id] = c.name
        except Exception:
            for c in started:
                self._remove(c)
            raise
        self.events.append(EventType.SIMULATION_EVENT, "simulation.env_started", simulation_id=sim_id,
                           status="RUNNING",
                           payload={"network": net_name, "targets": target_map,
                                    "agents": agent_map, "containers": [c.name for c in started]})
        return {"network": net_name, "bridge": bridge, "targets": target_map, "agents": agent_map}

    def teardown_simulation(self, sim_id: str) -> dict:
        removed = []
        for c in self.docker.containers.list(all=True, filters={"label": f"{LABEL_PREFIX}sim={sim_id}"}):
            self._remove(c)
            removed.append(c.name)
        net_name, _ = sim_net_names(sim_id)
        try:
            self.docker.networks.get(net_name).remove()
        except NotFound:
            pass
        self.events.append(EventType.SYSTEM_EVENT, "simulation.teardown", simulation_id=sim_id,
                           payload={"removed": removed})
        return {"removed": removed}

    # ---------------- Werkzeug-Ausführung (Phase 4) ----------------
    def get_container(self, name: str):
        return self.docker.containers.get(name)

    def container_ip(self, name: str, network_name: str) -> str:
        return self.ip_of(self.get_container(name), self.docker.networks.get(network_name))

    def exec_tool(self, container, argv: list[str], *, timeout_s: int, workdir: str = "/work") -> dict:
        """Führt eine **fertige, von der Policy freigegebene** Kommandozeile in einem laufenden
        Lab-Container aus. Agenten rufen das nie direkt – nur der Tool Execution Manager.

        Das Zeitlimit erzwingt `timeout` IM Container (GNU coreutils), damit ein hängendes Werkzeug
        den Container nicht blockiert. Rückgabe: Exitcode, getrennte Ausgabe, Zeitüberschreitung."""
        if isinstance(container, str):
            container = self.get_container(container)
        if container.status != "running":
            container.reload()
        if container.status != "running":
            raise SandboxError(f"Container {container.name} läuft nicht ({container.status})")
        wrapped = ["timeout", "-k", "5", str(int(timeout_s)), *argv]
        t0 = time.monotonic()
        res = container.exec_run(wrapped, demux=True, workdir=workdir, user="10001:10001",
                                 environment={"HOME": "/work"})
        dur = round(time.monotonic() - t0, 2)
        out, err = res.output if isinstance(res.output, tuple) else (res.output, None)
        stdout = (out or b"").decode(errors="replace")
        stderr = (err or b"").decode(errors="replace")
        timed_out = res.exit_code == 124
        return {"exit_code": res.exit_code, "stdout": stdout[:200_000], "stderr": stderr[:20_000],
                "timed_out": timed_out, "duration_s": dur}

    # ---------------- Blue-Sensor (Netz-Mitschnitt, Phase-8-Ausblick umgesetzt) ----------------
    def ensure_capture_sensor(self, sim_id: str):
        """Startet (einmal pro Simulation) einen eigenen Sensor-Container am Sim-Netz, der im Hintergrund
        mitschneidet. Bewusste, dokumentierte Ausnahme: dieser EINE Container läuft als root mit nur
        NET_RAW (für Rohsockets), sonst voll gehärtet (read-only, no-new-privileges, nur internes
        Sim-Netz → kein Host/Internet dank Firewall + internal). Kein Agenten-Code; festes Kommando."""
        from docker.types import Ulimit
        net_name, _ = sim_net_names(sim_id)
        net = self.docker.networks.get(net_name)        # Sim muss laufen
        name = f"{net_name}-sensor"
        try:
            c = self.docker.containers.get(name)
            if c.status == "running":
                return c
            self._remove(c)
        except NotFound:
            pass
        c = self.docker.containers.run(
            TOOLS_IMAGE, ["dumpcap", "-i", "eth0", "-w", "/work/cap.pcap", "-q"],
            name=name, detach=True, network=net.name, user="0:0", privileged=False,
            cap_drop=["ALL"], cap_add=["NET_RAW"],
            security_opt=["no-new-privileges:true", "apparmor=docker-default"],
            read_only=True, tmpfs={"/work": "rw,size=128m,nosuid,nodev"},
            pids_limit=64, mem_limit="128m", memswap_limit="128m", nano_cpus=int(0.5 * 1e9),
            ipc_mode="private", init=True, runtime="runc",
            ulimits=[Ulimit(name="nofile", soft=1024, hard=1024)],
            labels={f"{LABEL_PREFIX}managed": "true", f"{LABEL_PREFIX}sim": sim_id,
                    f"{LABEL_PREFIX}role": "sensor", f"{LABEL_PREFIX}zone": "sim"})
        self.events.append(EventType.SIMULATION_EVENT, "sensor.started", simulation_id=sim_id,
                           payload={"container": name})
        return c

    def run_sensor(self, sim_id: str) -> dict:
        """Stellt den Sensor sicher und liest den aktuellen Gesprächs-Überblick (tshark conv,ip)."""
        t0 = time.monotonic()
        self.ensure_capture_sensor(sim_id)
        for _ in range(10):      # kurz warten, bis dumpcap die pcap-Datei angelegt hat
            r = self.get_container(f"{sim_net_names(sim_id)[0]}-sensor").exec_run(
                ["sh", "-c", "test -f /work/cap.pcap && echo ok"], user="0:0")
            if b"ok" in r.output:
                break
            time.sleep(0.3)
        res = self.get_container(f"{sim_net_names(sim_id)[0]}-sensor").exec_run(
            ["tshark", "-r", "/work/cap.pcap", "-q", "-z", "conv,ip"], user="0:0")
        out = (res.output or b"").decode(errors="replace")
        return {"exit_code": 0, "stdout": out[:200_000], "stderr": "", "timed_out": False,
                "duration_s": round(time.monotonic() - t0, 2)}

    # ---------------- Live-Verbrauch (echte Container-Statistik) ----------------
    @staticmethod
    def _stats_to_usage(s: dict) -> dict | None:
        cpu, pre = s.get("cpu_stats", {}), s.get("precpu_stats", {})
        cpu_total = (cpu.get("cpu_usage") or {}).get("total_usage", 0)
        pre_total = (pre.get("cpu_usage") or {}).get("total_usage", 0)
        online = cpu.get("online_cpus") or len((cpu.get("cpu_usage") or {}).get("percpu_usage") or []) or 1
        cpu_delta = cpu_total - pre_total
        sys_delta = cpu.get("system_cpu_usage", 0) - pre.get("system_cpu_usage", 0)
        cpu_pct = (cpu_delta / sys_delta) * online * 100 if sys_delta > 0 and cpu_delta > 0 else 0.0
        mem = s.get("memory_stats", {})
        usage = mem.get("usage", 0)
        stats_m = mem.get("stats", {}) or {}
        cache = stats_m.get("inactive_file", stats_m.get("cache", 0)) or 0
        used = max(0, usage - cache)
        limit = mem.get("limit", 0)
        return {"cpu_percent": round(cpu_pct, 1), "mem_mb": round(used / 1e6, 1),
                "mem_limit_mb": round(limit / 1e6, 1) if limit else None,
                "mem_percent": round(100 * used / limit, 1) if limit else None}

    def container_stats(self, container) -> dict | None:
        try:
            s = container.stats(stream=False)
            return self._stats_to_usage(s)
        except (APIError, OSError, KeyError, ZeroDivisionError):
            return None

    def live_agent_stats(self) -> list[dict]:
        """Echter Live-Verbrauch der aktuell laufenden Agenten-Container (nur während einer Simulation)."""
        out = []
        for c in self.docker.containers.list(filters={"label": f"{LABEL_PREFIX}agent"}):
            if c.status != "running":
                continue
            st = self.container_stats(c)
            if st is None:
                continue
            lb = c.labels
            out.append({"agent_id": lb.get(f"{LABEL_PREFIX}agent"), "team": lb.get(f"{LABEL_PREFIX}team"),
                        "container": c.name, **st})
        return out

    # ---------------- Übersicht ----------------
    def list_containers(self) -> list[dict]:
        out = []
        for c in self.docker.containers.list(all=True, filters={"label": f"{LABEL_PREFIX}managed=true"}):
            hc = c.attrs["HostConfig"]
            lb = c.labels
            out.append({
                "name": c.name, "status": c.status, "image": c.attrs["Config"]["Image"],
                "zone": lb.get(f"{LABEL_PREFIX}zone"), "simulation_id": lb.get(f"{LABEL_PREFIX}sim"),
                "agent_id": lb.get(f"{LABEL_PREFIX}agent"), "team": lb.get(f"{LABEL_PREFIX}team"),
                "networks": sorted((c.attrs["NetworkSettings"]["Networks"] or {}).keys()),
                "limits": {"memory": hc.get("Memory"), "nano_cpus": hc.get("NanoCpus"),
                           "pids": hc.get("PidsLimit")},
                "security": {"read_only": hc.get("ReadonlyRootfs"), "cap_add": hc.get("CapAdd") or [],
                             "security_opt": hc.get("SecurityOpt"), "user": c.attrs["Config"].get("User")},
            })
        return out

    def list_networks(self) -> list[dict]:
        return [{"name": n.name, "internal": n.attrs.get("Internal"),
                 "bridge": (n.attrs.get("Options") or {}).get("com.docker.network.bridge.name"),
                 "zone": (n.attrs.get("Labels") or {}).get(f"{LABEL_PREFIX}zone"),
                 "subnet": ((n.attrs.get("IPAM") or {}).get("Config") or [{}])[0].get("Subnet")}
                for n in self.docker.networks.list(filters={"label": f"{LABEL_PREFIX}managed=true"})]

    # ---------------- Not-Aus ----------------
    def emergency_stop(self) -> dict:
        """Unabhängig von jeder KI: Firewall dicht, alle Lab-Container hart beenden, Netze trennen."""
        result = {"firewall_lockdown": None, "killed": [], "networks_cleared": [], "errors": []}
        try:
            self.firewall.lockdown()
            result["firewall_lockdown"] = True
        except Exception as e:  # noqa: BLE001 – Not-Aus läuft trotzdem weiter
            result["firewall_lockdown"] = False
            result["errors"].append(f"Firewall-Lockdown: {e}")
        try:
            for c in self.docker.containers.list(filters={"label": f"{LABEL_PREFIX}managed=true"}):
                try:
                    c.kill()
                    result["killed"].append(c.name)
                except APIError as e:
                    result["errors"].append(f"kill {c.name}: {e}")
            for n in self.docker.networks.list(filters={"label": f"{LABEL_PREFIX}managed=true"}):
                n.reload()
                for cid in list((n.attrs.get("Containers") or {}).keys()):
                    try:
                        n.disconnect(cid, force=True)
                    except APIError as e:
                        result["errors"].append(f"disconnect {cid[:12]}: {e}")
                result["networks_cleared"].append(n.name)
        except Exception as e:  # noqa: BLE001
            result["errors"].append(f"Docker: {e}")
        self.events.append(EventType.SECURITY_EVENT, "sandbox.emergency_stop",
                           status="OK" if not result["errors"] else "PARTIAL", payload=result)
        return result

    def release_lockdown(self) -> dict:
        r = self.firewall.apply()
        self.events.append(EventType.SECURITY_EVENT, "sandbox.firewall_apply", payload=r)
        return r
