"""Auswertung der Werkzeugausgabe zu belastbaren Fakten (Phase 4).

Ein Agent kann behaupten, was er will – Punkte und Fortschritt entstehen nur aus Fakten, die die
Engine selbst aus der echten Werkzeugausgabe liest. Diese Parser sind bewusst eng: Sie erkennen nur
klar strukturierte Standardausgaben und geben sonst nichts zurück.
"""
from __future__ import annotations

import re

# Nur horizontaler Zwischenraum ([ \t]) zwischen den Feldern – sonst griffe das gierige .* über
# die Zeilengrenze und zöge die nächste Portzeile mit in die erste hinein.
_NMAP_PORT = re.compile(r"^(\d{1,5})/tcp[ \t]+(open|open\|filtered)[ \t]+(\S+)(?:[ \t]+([^\n]*))?$",
                        re.MULTILINE)
_NMAP_UP = re.compile(r"Host is up", re.IGNORECASE)
_HTTP_STATUS = re.compile(r"^HTTP/\d(?:\.\d)?\s+(\d{3})", re.MULTILINE)
_HTTP_SERVER = re.compile(r"^Server:\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def parse(tool_id: str, stdout: str) -> dict:
    """Gibt strukturierte Fakten zurück: {kind, ...}. Leeres/unklares Ergebnis → {'kind': 'none'}."""
    if tool_id in ("recon.port_scan", "recon.banner", "defense.port_inventory"):
        ports = [{"port": int(p), "state": st.split("|")[0], "service": svc,
                  "detail": (extra or "").strip()[:200]}
                 for p, st, svc, extra in _NMAP_PORT.findall(stdout)]
        return {"kind": "open_ports", "open_ports": ports, "count": len(ports)}
    if tool_id == "recon.host_discovery":
        return {"kind": "host_state", "up": bool(_NMAP_UP.search(stdout))}
    if tool_id == "recon.http_head":
        st = _HTTP_STATUS.search(stdout)
        sv = _HTTP_SERVER.search(stdout)
        return {"kind": "http", "status": int(st.group(1)) if st else None,
                "server": sv.group(1).strip()[:200] if sv else None}
    if tool_id == "defense.traffic_capture":
        # Zahl der IP-Gespräche aus dem tshark-Bericht: Zeilen der Form "<ip> <-> <ip>".
        peers = len(_CONV.findall(stdout))
        return {"kind": "capture", "conversations": peers}
    return {"kind": "none"}


_CONV = re.compile(r"^\s*\d+\.\d+\.\d+\.\d+\s+<->\s+\d+\.\d+\.\d+\.\d+", re.MULTILINE)
