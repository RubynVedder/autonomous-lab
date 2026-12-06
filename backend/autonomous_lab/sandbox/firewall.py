"""Client für das root-eigene Firewall-Werkzeug (Entscheidung E1/E2)."""
import hashlib
import json
import re
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..config import ROOT

TOOL = Path("/usr/local/sbin/autonomous-lab-firewall")
REPO_TOOL = ROOT / "scripts" / "firewall" / "autonomous-lab-firewall"


@dataclass
class FirewallStatus:
    installed: bool
    tool_secure: bool
    tool_current: bool
    sudo_ok: bool
    lab_table: bool
    lockdown: bool
    missing_rules: list[str] = field(default_factory=list)
    error: str | None = None
    # Zähler verworfener Pakete je Regel (aus nftables), z. B. {"al: lab -> host verboten": 12}
    drop_counters: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Simulation darf nur starten, wenn alles stimmt und kein Lockdown aktiv ist."""
        return (self.installed and self.tool_secure and self.tool_current and self.sudo_ok
                and self.lab_table and not self.lockdown and not self.missing_rules)


def expected_comments(script: Path = REPO_TOOL) -> list[str]:
    text = script.read_text()
    rules_part = text.split("rules() {", 1)[1].split("lock_rules()", 1)[0]
    return re.findall(r'comment "(al: [^"]+)"', rules_part)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Firewall:
    def __init__(self, tool: Path = TOOL, repo_tool: Path = REPO_TOOL, runner=subprocess.run):
        self.tool = tool
        self.repo_tool = repo_tool
        self._run = runner

    def _sudo(self, action: str) -> dict:
        r = self._run(["sudo", "-n", str(self.tool), action], capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            raise PermissionError((r.stderr or r.stdout).strip()[:300] or f"exit {r.returncode}")
        return json.loads(r.stdout)

    def _tool_secure(self) -> bool:
        st = self.tool.stat()
        parent = self.tool.parent.stat()
        return (st.st_uid == 0 and not (st.st_mode & (stat.S_IWGRP | stat.S_IWOTH))
                and parent.st_uid == 0 and not (parent.st_mode & (stat.S_IWGRP | stat.S_IWOTH)))

    def status(self) -> FirewallStatus:
        if not self.tool.exists():
            return FirewallStatus(False, False, False, False, False, False,
                                  error=f"{self.tool} nicht installiert – bitte "
                                        "`sudo ./scripts/firewall/install.sh` ausführen")
        secure = self._tool_secure()
        current = _sha(self.tool) == _sha(self.repo_tool)
        try:
            d = self._sudo("status")
        except (PermissionError, subprocess.SubprocessError, json.JSONDecodeError, OSError) as e:
            return FirewallStatus(True, secure, current, False, False, False, error=str(e))
        live = json.dumps(d.get("nft"))
        counters = {}
        for item in (d.get("nft") or {}).get("nftables", []):
            rule = item.get("rule")
            if not rule or "comment" not in rule:
                continue
            pk = next((e["counter"]["packets"] for e in rule.get("expr", []) if "counter" in e), None)
            if pk is not None:
                counters[rule["comment"]] = pk
        missing = [c for c in expected_comments(self.repo_tool) if json.dumps(c)[1:-1] not in live]
        return FirewallStatus(True, secure, current, True, bool(d.get("lab_table")), bool(d.get("lockdown")),
                              missing if d.get("lab_table") else [], None if current else
                              "installiertes Werkzeug weicht vom Repo ab – install.sh erneut ausführen",
                              counters)

    def apply(self) -> dict:
        return self._sudo("apply")

    def lockdown(self) -> dict:
        return self._sudo("lockdown")

