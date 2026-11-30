# Studio Org Control Plane (`noesis-atelier/.github`)

Canonical AAIF agent SSOT for `noesis-atelier/.github` (`studio-org-dot-github`) across all 7 active supported runtimes (Antigravity, Codex, Claude Code via `CLAUDE.md` -> `@AGENTS.md`, Gemini CLI, OpenCode, Orca `1.4.281`, `pi`; `omp`/`qmd`/`omc`/`omx`/`muse`/`dsh` retired per `agy-sota-convergence` `76df7601`; pinned loopback `omniroute@3.8.54` allowed per owner intent).

## 1. Single Rule: LLM-Native Seamless Advanced Workflow Foundation

- **SOTA Upstream Convergence First:** Build strictly on pinned OSI-approved upstreams (`STUDIO_ORG_MANIFEST.json`, `STARRED_DOMAIN_OVERLAYS.json`, `UPSTREAM.md`, `upstream-map.toml`, `mise.toml`, `justfile`, `.pre-commit-config.yaml`).
- **Two-Tier Hybrid Boundary (ADR-0001):**
  - **Tier 1 (`PUBLIC`, Unlimited Free CI):** `noesis-atelier/.github`, `noesis-atelier/compounding-research`, and public GitHub Pages studios — zero secrets, zero local home paths, zero private account IDs, 40-char SHA-pinned GitHub Actions (`permissions: {}`, `step-security/harden-runner`, `zizmor --strict-collection --offline`, MIT `gitleaks`).
  - **Tier 2 (`PRIVATE`, `0` Private Actions Burn):** Domain repositories (`illustration-learning`, `touchdesigner-creative-av`, `compounding-research`, `personal-utilities`) gated locally via `just check` and `prek run --all-files`.
- **SPDX OSI Firewall:** Only OSI-approved licenses (`MIT`, `Apache-2.0`, `BSD-3-Clause`, `BSD-2-Clause`, `ISC`, `MPL-2.0`, `NCSA`, `GPL-3.0`, `AGPL-3.0`, `LGPL-2.1`, `LGPL-3.0`) enter domain overlays; `BSL*`, `BUSL*`, `ELv2`, `NOASSERTION`, `NONE`, `CC0-1.0`, `CC-BY-SA-4.0`, and non-commercial weights are rejected.
- **Agent & MCP Hygiene:**
  - `AGENTS.md` is the sole instruction source (`<= 20,000 B`); `CLAUDE.md` starts with `@AGENTS.md`; `GEMINI.md` links to `AGENTS.md`.
  - Zero custom in-repo hooks or retired shim dirs: `.codex/hooks.json`, `.claude/CLAUDE.md`, `.claude/rules`, `.omp`, `.omp/hooks*`, `.omp/mcp.json`, and `.omc` are banned.
  - `3/3` active runtime worker parity: `.codex/agents/*.toml` and `opencode.json` `agents` are generated from `.claude/agents/*.md` via `scripts/scaffold_tier0_repo.py --sync-workers` — never hand-edited.
  - `6/6` stdio MCP parity across `.mcp.json`, `.claude/settings.json`, `.codex/config.toml`, `.gemini/settings.json`, `opencode.json`, and `.pi/mcp.json` (`codebase-memory` + `xerj`) with zero global leaks.

## 2. Verification & Scaffolding Commands

```bash
just check                                                      # ruff + ast-grep + zizmor + gitleaks + unittest
python3 scripts/scaffold_tier0_repo.py --help                   # single-command project generator across 4 overlays
python3 -m unittest discover -s tests -v                        # validate manifest, overlays & 4-overlay scaffold generation
zizmor --strict-collection --offline .github/workflows/         # 0 workflow security findings
gitleaks dir --redact .                                         # 0 secret or hardcoded home-path leaks
ast-grep scan --config sgconfig.yml                             # 0 zero-self-invention violations
```
