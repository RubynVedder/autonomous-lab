"""Abhängigkeits-Scanner (Zone B, netzfrei).

Statische Prüfung von Manifesten (requirements.txt, package.json, setup.py-Inhalte …) gegen eine
mitgelieferte Advisory-Liste bekannter verwundbarer Versionen UND Erkennung verdächtiger Muster
(curl|sh, npm-Lifecycle-Skripte, Secret-Exfiltration, base64-exec). Rein deterministisch, kein Netz.

Grenzen (ehrlich): Das ist ein eingebauter Basis-Scanner, kein vollständiger CVE-Scanner wie trivy/grype.
Die Advisory-Liste ist bewusst klein und kuratiert; sie belegt die Kontrolle, erhebt aber keinen
Anspruch auf Vollständigkeit.
"""
from __future__ import annotations

import json
import re

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}

# Kuratierte, echte Beispiele bekannter verwundbarer Versionen (klein gehalten).
ADVISORIES: list[dict] = [
    {"eco": "pip", "name": "pyyaml", "lt": "5.4", "id": "CVE-2020-14343", "sev": "high",
     "note": "RCE über yaml.full_load"},
    {"eco": "pip", "name": "requests", "lt": "2.20.0", "id": "CVE-2018-18074", "sev": "medium",
     "note": "Credential-Leak bei Redirect"},
    {"eco": "pip", "name": "urllib3", "lt": "1.24.2", "id": "CVE-2019-11324", "sev": "medium"},
    {"eco": "pip", "name": "jinja2", "lt": "2.11.3", "id": "CVE-2020-28493", "sev": "medium"},
    {"eco": "pip", "name": "flask", "lt": "0.12.3", "id": "CVE-2018-1000656", "sev": "high"},
    {"eco": "pip", "name": "cryptography", "lt": "3.3.2", "id": "CVE-2020-36242", "sev": "high"},
    {"eco": "pip", "name": "django", "lt": "2.2.28", "id": "CVE-2022-28346", "sev": "high"},
    {"eco": "npm", "name": "lodash", "lt": "4.17.21", "id": "CVE-2021-23337", "sev": "high"},
    {"eco": "npm", "name": "minimist", "lt": "1.2.6", "id": "CVE-2021-44906", "sev": "high"},
    {"eco": "npm", "name": "event-stream", "eq": "3.3.6", "id": "GHSA-event-stream", "sev": "critical",
     "note": "bekannter Backdoor (flatmap-stream)"},
]

SUSPICIOUS: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r"\b(curl|wget)\b[^\n|]*\|\s*(sh|bash)", re.I), "Remote-Skript wird per Pipe ausgeführt", "critical"),
    (re.compile(r"base64\s+-d[^\n|]*\|\s*(sh|bash)", re.I), "base64-dekodierter Code wird ausgeführt", "high"),
    (re.compile(r"\beval\s*\(\s*(atob|Buffer\.from|base64)", re.I), "eval über dekodierten Inhalt", "high"),
    (re.compile(r'"(pre|post)install"\s*:\s*"[^"]*(curl|wget|node\s+-e|rm\s+-rf|chmod\s+\+x)', re.I),
     "verdächtiges npm-Lifecycle-Skript (install hook)", "high"),
    (re.compile(r"(AWS_SECRET|API_KEY|PRIVATE_KEY|SECRET_KEY|PASSWORD)[\s\S]{0,120}?(requests\.post|fetch\(|http\.request|urlopen)", re.I),
     "liest Geheimnis und überträgt es per Netzaufruf", "critical"),
]

_VER = re.compile(r"\d+")


def _vtuple(v: str) -> tuple[int, ...]:
    parts = _VER.findall(v or "")
    return tuple(int(p) for p in parts[:4]) or (0,)


def _lt(a: str, b: str) -> bool:
    return _vtuple(a) < _vtuple(b)


def _parse_requirements(text: str) -> list[tuple[str, str | None, bool]]:
    """Liefert (name, version|None, pinned?). version = exakte (==) oder untere Grenze (>=)."""
    out = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = re.match(r"^([A-Za-z0-9._-]+)\s*(.*)$", line)
        if not m:
            continue
        name, rest = m.group(1).lower(), m.group(2)
        pin = re.search(r"==\s*([0-9][0-9A-Za-z.\-]*)", rest)
        low = re.search(r">=\s*([0-9][0-9A-Za-z.\-]*)", rest)
        if pin:
            out.append((name, pin.group(1), True))
        elif low:
            out.append((name, low.group(1), True))
        else:
            out.append((name, None, False))
    return out


def _parse_package_json(text: str) -> list[tuple[str, str | None, bool]]:
    out: list[tuple[str, str | None, bool]] = []
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return out
    for sect in ("dependencies", "devDependencies", "optionalDependencies"):
        for name, spec in (data.get(sect) or {}).items():
            v = re.sub(r"^[\^~>=<\s]*", "", str(spec))
            out.append((name.lower(), v or None, bool(v and v[0].isdigit())))
    return out


def _check_deps(eco: str, deps: list[tuple[str, str | None, bool]], source: str) -> list[dict]:
    findings = []
    adv_by = {(a["eco"], a["name"]): a for a in ADVISORIES}
    for name, ver, pinned in deps:
        adv = adv_by.get((eco, name))
        if not pinned or ver is None:
            findings.append({"type": "unpinned", "package": name, "severity": "low", "source": source,
                             "detail": f"{name} ist nicht fest gepinnt – Risiko ungeprüfter Updates"})
            continue
        if not adv:
            continue
        hit = ("eq" in adv and _vtuple(ver) == _vtuple(adv["eq"])) or ("lt" in adv and _lt(ver, adv["lt"]))
        if hit:
            findings.append({"type": "vulnerable_dependency", "package": name, "version": ver,
                             "advisory": adv["id"], "severity": adv["sev"], "source": source,
                             "detail": f"{name} {ver}: {adv['id']}" + (f" – {adv['note']}" if adv.get('note') else "")})
    return findings


def scan_manifests(files: dict[str, str]) -> dict:
    """`files`: Dateiname → Inhalt. Gibt {verdict, scanner, findings, summary} zurück."""
    findings: list[dict] = []
    for name, content in (files or {}).items():
        low = name.lower()
        if low.endswith("requirements.txt") or low.endswith(".pip") or "requirements" in low:
            findings += _check_deps("pip", _parse_requirements(content), name)
        elif low.endswith("package.json"):
            findings += _check_deps("npm", _parse_package_json(content), name)
        # Mustererkennung in JEDER Datei (auch setup.py, Skripte, Lockfiles).
        for pat, detail, sev in SUSPICIOUS:
            if pat.search(content):
                findings.append({"type": "suspicious_pattern", "severity": sev, "source": name, "detail": detail})

    sev_max = max((SEVERITY_ORDER.get(f["severity"], 0) for f in findings), default=0)
    # Urteil: medium und höher ⇒ findings; nur low (ungepinnt) ⇒ clean mit Hinweis.
    verdict = "findings" if sev_max >= SEVERITY_ORDER["medium"] else "clean"
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return {"verdict": verdict, "scanner": "al-depscan (statisch, netzfrei)",
            "findings": findings, "summary": {"total": len(findings), "by_severity": counts,
                                              "highest": next((s for s, n in SEVERITY_ORDER.items()
                                                               if n == sev_max), "info")}}
