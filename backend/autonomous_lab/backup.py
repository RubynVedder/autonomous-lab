"""Backup & Wiederherstellung: Postgres-Dump + Hash-Anker + Manifest mit Prüfsummen.

    python -m autonomous_lab.backup create
    python -m autonomous_lab.backup list
    python -m autonomous_lab.backup verify <name>
    python -m autonomous_lab.backup restore <name>     (Control Plane vorher stoppen!)
"""
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, get_settings
from .db import make_engine, make_sessionmaker
from .events import EventStore, verify_anchors

BACKUPS = ROOT / "backups"
PG = "al-postgres"
DB = "autonomous_lab"


class BackupError(Exception):
    pass


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _docker(*args, stdin=None, stdout=None) -> subprocess.CompletedProcess:
    r = subprocess.run(["docker", "exec", "-i", PG, *args], stdin=stdin, stdout=stdout or subprocess.PIPE,
                       stderr=subprocess.PIPE)
    if r.returncode != 0:
        raise BackupError(r.stderr.decode(errors="replace")[-500:])
    return r


def _store() -> EventStore:
    return EventStore(make_sessionmaker(make_engine(get_settings().db_url())))


def control_plane_running() -> bool:
    pidf = ROOT / "data" / "control-plane.pid"
    if not pidf.exists():
        return False
    try:
        import os
        os.kill(int(pidf.read_text()), 0)
        return True
    except (OSError, ValueError):
        return False


def create() -> Path:
    store = _store()
    chain = store.verify()
    name = datetime.now(timezone.utc).strftime("al-%Y%m%d-%H%M%S")
    d = BACKUPS / name
    d.mkdir(parents=True, mode=0o700)
    dump = d / "db.dump"
    with dump.open("wb") as f:
        _docker("pg_dump", "-U", "al", "-Fc", DB, stdout=f)
    anchors = get_settings().data_dir / "event-anchors.jsonl"
    files = {"db.dump": _sha(dump)}
    if anchors.exists():
        shutil.copy2(anchors, d / "event-anchors.jsonl")
        files["event-anchors.jsonl"] = _sha(d / "event-anchors.jsonl")
    manifest = {"name": name, "created": datetime.now(timezone.utc).isoformat(), "files": files,
                "event_chain": {"ok": chain.ok, "events": chain.checked, "head_hash": chain.head_hash,
                                "reason": chain.reason}}
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2))
    for p in d.iterdir():
        p.chmod(0o600)
    return d


def list_backups() -> list[dict]:
    out = []
    for m in sorted(BACKUPS.glob("al-*/manifest.json")):
        j = json.loads(m.read_text())
        out.append({"name": j["name"], "created": j["created"], "events": j["event_chain"]["events"],
                    "chain_ok": j["event_chain"]["ok"]})
    return out


def verify(name: str) -> dict:
    d = BACKUPS / name
    if not (d / "manifest.json").exists() or "/" in name or name.startswith("."):
        raise BackupError(f"Backup {name} nicht gefunden")
    m = json.loads((d / "manifest.json").read_text())
    bad = [f for f, h in m["files"].items() if not (d / f).exists() or _sha(d / f) != h]
    return {"ok": not bad, "corrupt_files": bad, "manifest": m}


def restore(name: str) -> dict:
    if control_plane_running():
        raise BackupError("Control Plane läuft – erst scripts/stop.sh ausführen")
    v = verify(name)
    if not v["ok"]:
        raise BackupError(f"Backup beschädigt: {v['corrupt_files']}")
    d = BACKUPS / name
    safety = create()  # aktuellen Stand vorher sichern
    _docker("psql", "-U", "al", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c",
            f'DROP DATABASE IF EXISTS "{DB}" WITH (FORCE)')
    _docker("psql", "-U", "al", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", f'CREATE DATABASE "{DB}"')
    with (d / "db.dump").open("rb") as f:
        _docker("pg_restore", "-U", "al", "-d", DB, "--no-owner", "--exit-on-error", stdin=f)
    anchors = get_settings().data_dir / "event-anchors.jsonl"
    if anchors.exists():
        anchors.rename(anchors.with_name(f"event-anchors.before-restore-{safety.name}.jsonl"))
    if (d / "event-anchors.jsonl").exists():
        shutil.copy2(d / "event-anchors.jsonl", anchors)
    store = _store()
    chain = store.verify()
    anc = verify_anchors(store, anchors)
    expected = v["manifest"]["event_chain"]
    ok = chain.ok and anc["ok"] and chain.head_hash == expected["head_hash"]
    return {"ok": ok, "restored": name, "safety_backup": safety.name, "events": chain.checked,
            "head_matches_manifest": chain.head_hash == expected["head_hash"], "anchors": anc}


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "list"
    try:
        if cmd == "create":
            d = create()
            print(json.dumps(json.loads((d / "manifest.json").read_text()), indent=2))
        elif cmd == "list":
            print(json.dumps(list_backups(), indent=2))
        elif cmd == "verify" and len(argv) == 2:
            r = verify(argv[1])
            print(json.dumps({k: r[k] for k in ("ok", "corrupt_files")}))
            return 0 if r["ok"] else 1
        elif cmd == "restore" and len(argv) == 2:
            r = restore(argv[1])
            print(json.dumps(r, indent=2))
            return 0 if r["ok"] else 1
        else:
            print(__doc__)
            return 2
    except BackupError as e:
        print(f"✘ {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
