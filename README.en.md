# AUTONOMOUS LAB by Rubyn AI

🇩🇪 [Deutsche Fassung](README.md)

[![AUTONOMOUS LAB – watch the video](https://img.youtube.com/vi/GXVtxluSuqI/hqdefault.jpg)](https://youtu.be/GXVtxluSuqI)

**All features in just over 2 minutes:** sandbox, registries, safety preflight, a real autonomous red-vs-blue run (red 25/25, blue 10/10), event timeline, self-audit – https://youtu.be/GXVtxluSuqI

Isolated, local **multi-agent cyber range** (Red / Blue / White Team). Language models from [Ollama](https://ollama.com) drive attacker and defender agents that compete inside sealed-off Docker containers – against **their own simulated lab targets**, never against real networks.

**Guiding principle: the AI thinks, the engine decides.** Agents only propose a tool and its parameters (JSON). A deterministic White Team policy (no LLM) checks every request and executes it exclusively inside the isolated simulation zone. Points are awarded only for real tool results produced by the engine – never for a model's claims.

## 📦 Download

**[Release v1.0.0](https://github.com/RubynVedder/autonomous-lab/releases/tag/v1.0.0)** – source code as ZIP, installation see below.

## Features

| Area | Content |
|---|---|
| **Control plane** | FastAPI (127.0.0.1:8900), the only user of the Docker socket, React UI with 17 pages |
| **Sandbox** | Hardened containers (cap_drop ALL, read-only, no-new-privileges, resource limits), optional **gVisor** and a dedicated **AppArmor** profile |
| **Network zones** | A: GitHub allowlist proxy only · B: no network (scanners) · C: simulation, internal, no internet and no host access |
| **Host firewall** | nftables table `inet autonomous_lab` – mandatory, otherwise no simulation starts; emergency stop (`lockdown`) |
| **Tool catalogue** | registered operations with parameter schema (nmap, curl, tshark …), rate limit per agent |
| **Simulation** | scenario builder (templates + custom scenarios as JSON), objectives scored from facts only |
| **Red vs. Blue** | autonomous rounds with budget/time limits, Blue sensor (packet capture), live scoreboard |
| **Analytics** | performance per agent/model, attack correlation, tamper-evident event log (SHA-256 hash chain) |
| **Security test suite** | self-audit (ATK-001…018, DEF-001…005) with honest verdicts PASS/PARTIAL/FAIL/N_A |

## Requirements

- Linux with cgroup v2, AppArmor, nftables (tested: Ubuntu 26.04)
- Docker 25+ with Compose v2 (user in group `docker`)
- Python 3.12+, Node.js 22+
- Ollama with at least one tool-calling model, e.g. `ollama pull qwen3:8b`
- `sudo` for three one-time root steps (firewall, optionally gVisor/AppArmor)

## Installation

```bash
git clone https://github.com/RubynVedder/autonomous-lab.git
cd autonomous-lab
scripts/setup.sh                     # venv, random DB password, .env, UI (--desktop: create launcher)
sudo ./scripts/firewall/install.sh   # MANDATORY: host firewall + sudoers rule for this tool only
sudo ./scripts/gvisor/install.sh     # optional: stronger kernel isolation
sudo ./scripts/apparmor/install.sh   # optional: dedicated AppArmor profile (with smoke test + self-rollback)
```

Read the root scripts before running them – they are short and commented. The Docker daemon is **not** reconfigured.

## First run

```bash
scripts/test.sh --unit     # unit tests without external services
scripts/start.sh           # start Postgres/Redis, check firewall, control plane → http://127.0.0.1:8900
```

In the UI:
1. **Preflight** – all checks green? (firewall, runtime, images, Ollama)
2. **Model Registry** – Ollama models are detected
3. **Team setup** – create one Red and one Blue agent, each with a model
4. **New simulation** – choose template `recon-basics`, start
5. **Live Simulation / Scoreboard** – follow rounds, tool results and objectives reached
6. **Security Test Suite** – run the self-audit

Agent images are built locally on first use (`images/`). Full tests incl. Docker/Postgres/Ollama: `scripts/test.sh`.

```bash
scripts/stop.sh            # --all also stops Postgres/Redis
scripts/backup.sh create   # back up DB + event anchors
```

## Configuration

See `.env.example` (prefix `AL_`). Important: `AL_OLLAMA_URL`, `AL_API_TOKEN` (required unless loopback only), `AL_SCHEDULER_CONCURRENCY`, `AL_MAX_MODEL_BYTES`, `AL_CONTAINER_RUNTIME`, `AL_APPARMOR_PROFILE`.

## Custom scenarios

In the UI under **Live Simulation → “+ Neue Simulation” → “Eigenes Szenario”** (JSON); validate first via `POST /api/scenarios/validate`. Templates and schema: `backend/autonomous_lab/simulation/scenarios.py`.

## Layout

```
backend/autonomous_lab/   control plane (api, sandbox/, tools/, simulation/, analytics/, security_suite …)
frontend/                 React/Vite UI
images/                   Dockerfiles: agent-base, agent-tools, repo-proxy
security/apparmor/        AppArmor profile
scripts/                  setup, start/stop, test, backup, firewall/gvisor/apparmor installers
tests/                    pytest (unit + integration)
docs/                     architecture, security concept, decisions, phases 1–8 (German; key docs in docs/en/)
```

The UI labels are German.

## Security notice

Use only on your own machine and against the bundled simulation targets. Isolation is multi-layered, but no substitute for a dedicated test system. Details: [`docs/en/02-ARCHITECTURE-AND-SECURITY.md`](docs/en/02-ARCHITECTURE-AND-SECURITY.md), [`docs/en/12-SECURITY-SUITE.md`](docs/en/12-SECURITY-SUITE.md).

## License

MIT, see [LICENSE](LICENSE).

---

Ideas, concepts and implementations in collaboration with Richel Vedder.
