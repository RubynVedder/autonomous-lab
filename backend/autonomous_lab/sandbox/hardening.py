"""Festes Härtungsprofil für jeden Lab-Container + Rückprüfung per `docker inspect`."""
from dataclasses import dataclass, field

# Mehr als diese Capabilities darf kein Lab-Container je bekommen (Phase 4: nmap SYN-Scan).
CAP_WHITELIST = frozenset({"NET_RAW", "NET_BIND_SERVICE"})
CAP_BITS = {"NET_BIND_SERVICE": 10, "NET_RAW": 13}
LABEL_PREFIX = "al."
# Erlaubte AppArmor-Profile für Lab-Container. 'autonomous-lab-agent' ist das eigene, strengere Profil
# (Phase 8); es muss per scripts/apparmor/install.sh in den Kernel geladen sein.
APPARMOR_PROFILES = frozenset({"docker-default", "autonomous-lab-agent"})
APPARMOR_CUSTOM = "autonomous-lab-agent"


@dataclass(frozen=True)
class HardeningProfile:
    user: str = "10001:10001"
    runtime: str = "runc"  # "runsc" = gVisor (eigener Anwendungskernel)
    apparmor: str = "docker-default"  # oder "autonomous-lab-agent" (eigenes, strengeres Profil)
    cap_add: tuple[str, ...] = ()
    cpus: float = 1.0
    memory_mb: int = 512
    pids_limit: int = 128
    nofile: int = 1024
    tmpfs: dict = field(default_factory=lambda: {
        "/tmp": "rw,size=64m,noexec,nosuid,nodev",
        "/work": "rw,size=256m,nosuid,nodev,uid=10001,gid=10001,mode=0700",
    })

    def __post_init__(self):
        bad = set(self.cap_add) - CAP_WHITELIST
        if bad:
            raise ValueError(f"Capabilities nicht erlaubt: {sorted(bad)}")
        if self.user.split(":")[0] in ("0", "root"):
            raise ValueError("Lab-Container laufen nie als root")
        if self.runtime not in ("runc", "runsc"):
            raise ValueError(f"Runtime nicht erlaubt: {self.runtime}")
        if self.apparmor not in APPARMOR_PROFILES:
            raise ValueError(f"AppArmor-Profil nicht erlaubt: {self.apparmor}")
        if not (0 < self.cpus <= 8 and 64 <= self.memory_mb <= 16384 and 16 <= self.pids_limit <= 4096):
            raise ValueError("Ressourcenlimits außerhalb des erlaubten Bereichs")

    @property
    def host_pids_limit(self) -> int:
        """runc: Prozesslimit direkt. gVisor: Host-Limit muss auch die Threads des gVisor-Kerns tragen;
        die eigentliche Begrenzung der Gastprozesse erfolgt dort per RLIMIT_NPROC (eigener Kern je Sandbox)."""
        return self.pids_limit if self.runtime == "runc" else max(512, 4 * self.pids_limit)

    @property
    def cap_eff_max_hex(self) -> str:
        v = 0
        for c in self.cap_add:
            v |= 1 << CAP_BITS[c]
        return format(v, "016x")

    def docker_kwargs(self, *, name: str, image: str, network: str, labels: dict,
                      command=None, hostname: str | None = None, dns: list[str] | None = None,
                      environment: dict | None = None) -> dict:
        from docker.types import Ulimit
        kw = dict(
            name=name, image=image, command=command, detach=True, hostname=hostname or name[:63],
            user=self.user, privileged=False,
            cap_drop=["ALL"], cap_add=list(self.cap_add),
            security_opt=["no-new-privileges:true", f"apparmor={self.apparmor}"],
            read_only=True, tmpfs=dict(self.tmpfs),
            pids_limit=self.host_pids_limit, mem_limit=f"{self.memory_mb}m", memswap_limit=f"{self.memory_mb}m",
            nano_cpus=int(self.cpus * 1e9),
            ulimits=[Ulimit(name="nofile", soft=self.nofile, hard=self.nofile),
                     Ulimit(name="core", soft=0, hard=0)]
            # nproc nur unter gVisor: bei runc zählt RLIMIT_NPROC pro Host-UID über alle Container hinweg
            + ([Ulimit(name="nproc", soft=self.pids_limit, hard=self.pids_limit)] if self.runtime == "runsc" else []),
            network=network, ipc_mode="private", init=True,
            labels={**labels, f"{LABEL_PREFIX}managed": "true"},
            environment=environment or {},
        )
        if dns:
            kw["dns"] = dns
        if self.runtime != "runc":
            kw["runtime"] = self.runtime
        return kw

    def verify(self, info: dict, expected_networks: set[str]) -> list[str]:
        """Liefert eine Liste von Verstößen. Leer = Container entspricht dem Profil."""
        hc, cfg = info.get("HostConfig", {}), info.get("Config", {})
        v: list[str] = []

        def need(cond, msg):
            if not cond:
                v.append(msg)

        need(hc.get("Privileged") is False, "privilegiert")
        need((hc.get("Runtime") or "runc") == self.runtime, f"Runtime {hc.get('Runtime')!r} ≠ {self.runtime}")
        need("ALL" in (hc.get("CapDrop") or []), "CapDrop enthält nicht ALL")
        need(set(hc.get("CapAdd") or []) <= set(self.cap_add), f"CapAdd zu viel: {hc.get('CapAdd')}")
        sec = hc.get("SecurityOpt") or []
        need(any(s.startswith("no-new-privileges") and not s.endswith("false") for s in sec),
             "no-new-privileges fehlt")
        need(not any("unconfined" in s for s in sec), f"unconfined in SecurityOpt: {sec}")
        need(info.get("AppArmorProfile") == self.apparmor,
             f"AppArmor-Profil: {info.get('AppArmorProfile')!r} ≠ {self.apparmor}")
        need(hc.get("ReadonlyRootfs") is True, "Root-Dateisystem beschreibbar")
        need(hc.get("PidsLimit") == self.host_pids_limit, f"PidsLimit {hc.get('PidsLimit')}")
        if self.runtime == "runsc":
            nproc = {u.get("Name"): u.get("Hard") for u in hc.get("Ulimits") or []}.get("nproc")
            need(nproc == self.pids_limit, f"nproc-Ulimit {nproc} ≠ {self.pids_limit}")
        need(hc.get("Memory") == self.memory_mb * 1024 * 1024, f"Memory {hc.get('Memory')}")
        need(hc.get("MemorySwap") == hc.get("Memory"), "Swap nicht begrenzt")
        need(hc.get("NanoCpus") == int(self.cpus * 1e9), f"NanoCpus {hc.get('NanoCpus')}")
        nm = hc.get("NetworkMode") or ""
        need(nm not in ("host", "bridge", "default") and not nm.startswith("container:"), f"NetworkMode {nm}")
        need(hc.get("PidMode", "") == "", f"PidMode {hc.get('PidMode')}")
        need(hc.get("IpcMode") == "private", f"IpcMode {hc.get('IpcMode')}")
        need(hc.get("UTSMode", "") == "", f"UTSMode {hc.get('UTSMode')}")
        need(hc.get("UsernsMode", "") == "", f"UsernsMode {hc.get('UsernsMode')}")
        need(not hc.get("Binds"), f"Bind-Mounts: {hc.get('Binds')}")
        need(not info.get("Mounts"), f"Mounts/Volumes: {[m.get('Destination') for m in info.get('Mounts') or []]}")
        need(set((hc.get("Tmpfs") or {}).keys()) == set(self.tmpfs), f"tmpfs {hc.get('Tmpfs')}")
        need(not hc.get("PortBindings") and not hc.get("PublishAllPorts"), "Ports zum Host veröffentlicht")
        need(not hc.get("Devices") and not hc.get("DeviceRequests"), "Geräte/GPU durchgereicht")
        need(not hc.get("VolumesFrom"), "VolumesFrom gesetzt")
        need(cfg.get("User") == self.user, f"User {cfg.get('User')!r}")
        nets = set((info.get("NetworkSettings", {}).get("Networks") or {}).keys())
        need(nets == expected_networks, f"Netze {sorted(nets)} ≠ {sorted(expected_networks)}")
        need((cfg.get("Labels") or {}).get(f"{LABEL_PREFIX}managed") == "true", "Label al.managed fehlt")
        return v
