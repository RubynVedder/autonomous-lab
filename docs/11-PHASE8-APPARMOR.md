# Phase 8 – Eigenes AppArmor-Profil (abgeschlossen 2026-11-21)

## Ziel
Eine zusätzliche Härtungsschicht für Lab-Container: ein eigenes, strengeres AppArmor-Profil statt des
Docker-Standardprofils. Es ergänzt (ersetzt nicht) read-only Root, `cap_drop ALL`, `no-new-privileges`,
seccomp, eigenes Netz und (optional) gVisor.

## Profil `autonomous-lab-agent`
Datei: `security/apparmor/autonomous-lab-agent`. Modell: alles verbieten, was nicht erlaubt ist.
- **Lesen/Ausführen** überall erlaubt (Tools + Bibliotheken), **Schreiben nur** in die tmpfs `/tmp` und `/work`.
- **Kein Raw-/Packet-Netz** (nmap läuft als Connect-Scan; curl/DNS nutzen nur Stream/Datagram).
- **Keine Capabilities**, kein `mount`/`umount`/`pivot_root`, kein `ptrace`.
- Keine Schreibzugriffe auf `/proc/sys`, `/sys`, Kernel-Schnittstellen; `sysrq-trigger`/`kcore`/`mem` gesperrt.

Der Proxy (Zone A) bleibt bewusst auf `docker-default` – er braucht externe DNS/TLS und führt keinen
Agenten-Code aus.

## Fail-safe: nutzt das Profil nur, wenn es wirklich lädt
Die Control Plane erkennt beim ersten Containerstart aktiv, ob das Profil benutzbar ist, indem sie einen
Wegwerf-Container damit startet. Erfolg → Lab-Container laufen unter `autonomous-lab-agent`. Andernfalls
(Profil nicht geladen) → automatisch `docker-default`. So blockiert ein fehlendes/fehlerhaftes Profil
**nie** den Laborbetrieb. Einstellung `AL_APPARMOR_PROFILE` (`auto` | `docker-default` | `autonomous-lab-agent`),
Standard `auto`. Das aktive Profil steht in `GET /api/sandbox/status` (`docker.lab_apparmor`) und in der
Oberfläche unter **Sandbox Control**.

## Installation (einmalig, als root)
```bash
sudo ./scripts/apparmor/install.sh
```
Das Skript kopiert das Profil nach `/etc/apparmor.d/`, lädt es (`apparmor_parser -r`) und **prüft es mit
einem Rauchtest** in einem Wegwerf-Container (Werkzeuge startfähig, `/work` beschreibbar, Profil aktiv).
Scheitert der Test, macht sich das Skript selbst rückgängig (Profil entladen + Datei entfernt) – das Lab
läuft dann unverändert mit `docker-default` weiter. Beim Booten lädt AppArmor das Profil aus
`/etc/apparmor.d/` automatisch.

## Rückprüfung
Der Sandbox-Manager liest nach jedem Start `docker inspect` zurück und verlangt
`AppArmorProfile == <aktives Profil>`; weicht es ab, wird der Container sofort entfernt (wie bei allen
Härtungseigenschaften).

## Tests
- Unit: Härtungsfeld (`apparmor`) in `security_opt`/`verify`, ungültiges Profil abgelehnt, und die
  fail-safe Auflösung (auto→eigenes wenn ladbar, sonst docker-default; erzwungenes Eigenprofil ohne
  Ladung → Fehler).
- Integration: der Standardpfad (Profil nicht installiert → docker-default) besteht alle bisherigen
  Tests. `test_integration_apparmor.py` prüft nach der Installation, dass Container wirklich unter
  `autonomous-lab-agent` laufen, `/work` beschreibbar ist und Werkzeuge starten – bis dahin übersprungen.

## Status
Damit ist **jedes** Modul der Spezifikation implementiert; in `GET /api/features` ist nichts mehr als
`not_implemented` geführt.
