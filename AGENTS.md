# Studio Org Control Plane (`noesis-atelier/.github`)

Canonical AAIF agent SSOT for `noesis-atelier/.github` across 7 active runtimes (Antigravity, Codex, Claude Code via `CLAUDE.md -> @AGENTS.md`, Gemini CLI, OpenCode, Orca `1.4.315`, `pi`; `omp`/`qmd`/`omc`/`omx`/`muse`/`dsh` retired). See [`docs/AGENT_GOVERNANCE.md`](docs/AGENT_GOVERNANCE.md) and [`docs/WORKSPACE_TOPOLOGY.md`](docs/WORKSPACE_TOPOLOGY.md).

## 1. Core Rules
- **Two-Ecosystem Isolation (`ADR-0001`, `ADR-0002`):** Zero trading/broker bleed (`MAC_BROKER_PORTS=0`); Tier-1 public repos use 40-char SHA-pinned CI (`permissions: {}`, `harden-runner`); Tier-2 private & air-gapped repos gate locally (`0` private Actions burn).
- **SPDX OSI Firewall:** Accept only OSI-approved upstreams (`STUDIO_ORG_MANIFEST.json`, `STARRED_DOMAIN_OVERLAYS.json`, `UPSTREAM.md`, `upstream-map.toml`); reject `BSL*`/`ELv2`/`NOASSERTION`/`CC0-1.0` (sole bounded exception: `just` `CC0-1.0`, matching `sota-harness` `ADR-0001`).
- **Agent & MCP Hygiene:** `AGENTS.md` (`<= 45L / <= 1,600c / 0 HTML comments`) is sole instruction SSOT; `3/3` workers synced via `just sync-workers`; `6/6` stdio MCP parity (`codebase-memory`, `xerj`); zero banned `.omp`/`.omc`/`.codex/hooks.json`/`.claude/{CLAUDE.md,rules}` files.

## 2. Commands
```bash
just check                                              # ruff + ast-grep + zizmor + gitleaks + validate + unittest
prek run --all-files                                    # pre-commit / prek gates
python3 scripts/scaffold_tier0_repo.py --help           # profile-aware scaffold generator
```
