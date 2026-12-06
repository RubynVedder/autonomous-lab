# Architecture & Security Concept

🇩🇪 [Deutsche Fassung](../02-ARCHITEKTUR-UND-SICHERHEIT.md)

## Core principle: the AI thinks, the engine decides
- **LLMs never run inside agent containers.** The control plane (host process) calls Ollama, receives a structured tool request (JSON), checks it deterministically (White Team policy) and executes it via the tool execution manager.
- Agent containers are pure **execution sandboxes** with no access to Ollama, the Docker socket, the host or the internet.
- Every statement by an agent is an `AGENT_CLAIM`. Points are only awarded for `TOOL_RESULT`/`SIMULATION_EVENT` entries that the engine itself produces or validates.

## Components
```
Host (lab user)
├── control-plane  (FastAPI, 127.0.0.1:8900)  ── sole Docker socket user
│   ├── white-team     deterministic policy engine (no LLM)
│   ├── scheduler      GPU queue with priorities, max. 1 model at a time
│   ├── agent-runtime  Red/Blue agent loops (async)
│   ├── tool-exec      wrapper: registered operations + parameter schemas only
│   ├── sandbox-mgr    container start with fixed hardening profile + self-test
│   ├── repo-mgr       pipeline DISCOVERED → … → INSTALLED/REJECTED
│   ├── sim-engine     state model + real lab containers
│   └── event-store    Postgres, append-only, SHA-256 hash chain
├── frontend (React/Vite, 127.0.0.1:8901)
└── Containers
    ├── al-postgres, al-redis           network al-core (localhost ports only)
    ├── Zone A al-repo                  egress ONLY via allowlist proxy (github.com …)
    ├── Zone B al-build                 no network; scanners: trivy/syft/grype/semgrep/gitleaks
    └── Zone C al-sim-<simid>           internal, no internet, no host
        ├── red-agent-NN / blue-agent-NN (Kali-based, one container each)
        └── lab targets (web server, DB, Linux server, monitoring …)
```

## Container hardening profile (every agent/target container)
`privileged=false`, `cap_drop=ALL` (+ only named caps per tool, e.g. `NET_RAW` for nmap SYN), `no-new-privileges`, `read_only=true` + tmpfs, `pids_limit`, `mem_limit`, `cpus`, storage quota, no host mounts, no socket, dedicated UID, default seccomp + dedicated AppArmor profile, network in zone C only.
After start, the sandbox manager reads back `docker inspect` and aborts if any value deviates. **In addition**, a probe container actively tries to reach the host, Ollama, the internet and other agents' directories – any successful connection means the start is refused.

## Network zones in practice
| Zone | Docker network | Egress | Host firewall |
|---|---|---|---|
| A Repository | dedicated bridge | only via proxy container with domain allowlist | drop bridge → host |
| B Build | `--network none` | none | – |
| C Simulation | `internal: true` per simulation | none | drop bridge → host, drop bridge ↔ other bridges |

## Tool catalogue – feasibility
| Tool | Planned | Note |
|---|---|---|
| Nmap, TShark | phase 4 | in the Kali image, needs NET_RAW |
| Suricata, Zeek, YARA | phase 4 | Blue sensors on the simulation network |
| OWASP ZAP | phase 4 | headless/API mode |
| Burp Suite Community | **not available** | no automation API in the Community Edition → listed visibly as “not automatable” |
| Greenbone CE | optional, later | ~8 GB RAM, many containers – only after approval |
| Wireshark | PCAP export only | GUI not usable by agents; TShark takes over |

## Limits, stated honestly
- A “Windows test server” does not run as a container → abstract simulation object, shown as `ABSTRACT`.
- Vulnerability models are implemented as deliberately misconfigured lab containers (e.g. weak password, open service) **or** as abstract states; both are marked separately in the UI.
- Docker isolation is not a VM boundary. If you need more: gVisor (`runsc`) as runtime – see decision E4 (`docs/03-ENTSCHEIDUNGEN-ZUR-FREIGABE.md`, German).

## Phase plan
Each phase: tests → fixes → security check → documentation → git commit.
