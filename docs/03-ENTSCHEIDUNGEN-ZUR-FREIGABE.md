# Sicherheitsrelevante Entscheidungen – Freigabe erforderlich

| ID | Thema | Empfehlung | Status |
|---|---|---|---|
| E1 | Host-Firewall (nftables) | Eigene Tabelle `inet autonomous_lab`: Verkehr von Lab-Bridges (`al-*`) zum Host und zwischen Lab-Netzen verwerfen. Einmalige Einrichtung per `sudo` durch den Nutzer; ohne aktive Regel startet keine Simulation. | freigegeben 2026-11-20 |
| E2 | Wer darf `sudo` für die Regel? | Skript `scripts/firewall-apply.sh` + gezielte sudoers-Zeile nur für dieses eine Skript (root-eigen, nicht beschreibbar), damit Not-Aus und Neustart ohne Passwort die Regeln setzen können. | freigegeben 2026-11-20 |
| E3 | Docker-Daemon | Bestehenden Daemon **nicht umkonfigurieren** (auf dem Host laufen evtl. andere Dienste). Control Plane ist einziger Socket-Nutzer. | freigegeben 2026-11-20 |
| E4 | Zusätzliche Runtime gVisor | Optional für Agenten-Container (stärkere Kernel-Isolation). Braucht Paketinstallation per sudo + Daemon-Neustart. Empfehlung: später, nach Phase 3. | freigegeben 2026-11-20 |
| E5 | Internet für Zone A | Nur über Proxy mit Allowlist: github.com, codeload.github.com, objects.githubusercontent.com, api.github.com. Weitere Domains nur manuell. | freigegeben 2026-11-20 |
| E6 | Kali-Image | Offizielles `kalilinux/kali-rolling` mit Digest-Pinning, Tools per eigenem Dockerfile in Zone B gebaut. | freigegeben 2026-11-20 |
