# ADR-0001: Two-Tier Hybrid Org Boundary, SPDX-OSI Starred Overlays & LLM-Native Tier-0 Project Scaffold

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decision Makers:** Studio Org Owner & Tier-0 Foundation Lead
- **Standard:** MADR 4.0

## Context and Problem Statement

Non-trading personal and creative-engineering repositories (illustration & learning, TouchDesigner creative AV, compounding multi-agent research, and sovereign workstation utilities) need consistent Tier-0 SOTA agent hygiene, supply-chain security, and upstream convergence without burning private GitHub Actions minutes or duplicating custom boilerplate.

## Decision Outcome

1. **Two-Tier Hybrid Org Boundary:**
   - **Tier 1 (`PUBLIC`, Unlimited Free CI):** `noesis-atelier/.github` hosts reusable 40-char SHA-pinned workflows (`_tier0-python-gate.yml`, `_tier0-web-creative-gate.yml`, `_tier0-security-gate.yml`, `ci.yml`), `STUDIO_ORG_MANIFEST.json`, `STARRED_DOMAIN_OVERLAYS.json`, and the single-command project generator (`scripts/scaffold_tier0_repo.py`).
   - **Tier 2 (`PRIVATE`, `0` Private Actions Burn):** Domain projects run local `just` + `prek` + `ruff` + `ast-grep` + `gitleaks` + `zizmor` gates.
2. **Strict SPDX-OSI Firewall (`644` Starred Repos Audited):** Only OSI-approved licenses enter `STARRED_DOMAIN_OVERLAYS.json`; `BSL*`, `BUSL*`, `ELv2`, `NOASSERTION`, `NONE`, `CC0-1.0`, `CC-BY-SA-4.0`, and non-commercial weight exceptions are rejected. *(Amended `2026-12-22`: records two bounded personal-workspace exceptions — `just` `CC0-1.0` per `sota-harness` `ADR-0001` and `xerj` `v1.0.0-rc.107` prebuilt binary bundling proprietary model crates since `rc.101`, source `Apache-2.0`, per `sota-harness` `ADR-0006`; org-wide scope pending owner confirmation.)*
3. **LLM-Native Seamless Advanced Workflow Foundation Rule:** Every scaffolded repository includes `AGENTS.md` (`<= 20,000 B`), `CLAUDE.md` (`@AGENTS.md`), `GEMINI.md`, `UPSTREAM.md`, `upstream-map.toml`, `UPSTREAM_SKILLS_LOCK.json`, `mise.toml`, `justfile`, `.pre-commit-config.yaml`, `rules/zero_self_invention.yml`, `.gitleaks.toml`, `orca.yaml` (`1.4.315`), `3/3` active generated runtime workers (`.claude/agents` -> `.codex/agents` + `opencode.json`; retired `.omp`/`omniroute` excluded), `6/6` stdio MCP parity with zero global leaks, zero banned in-repo hooks, and MADR 4.0 `docs/adr/CATALOG.md`.

## Verification

- `python3 -m unittest discover -s tests -v`
- `ruff check . && ruff format --check scripts tests`
- `zizmor --strict-collection --offline .github/workflows/`
- `gitleaks dir --redact .`
- `ast-grep scan --config sgconfig.yml`
