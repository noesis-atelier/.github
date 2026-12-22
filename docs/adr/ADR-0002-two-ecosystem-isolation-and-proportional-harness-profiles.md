# ADR-0002: Two-Ecosystem Isolation & Proportional Harness Profiles

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decision Makers:** Studio Org Owner & Tier-0 Foundation Lead
- **Standard:** MADR 4.0
- **Supersedes / Extends:** Extends [ADR-0001](ADR-0001-two-tier-hybrid-org-and-spdx-overlays.md)

## Context and Problem Statement

As the `noesis-atelier` portfolio expanded across lightweight ops utilities (`nas-ops`, `phoyo`), creative learning studios (`week9-pixel-studio`, `week10-sound-studio`, `week11-sound-lab`), book/course pipelines (`librarium`, `librarium-course`), and full multi-runtime R&D environments (`td-studio`, `compounding-research`, `illustration-studio`, plus air-gapped local vaults), two structural problems became clear:

1. **Cross-Ecosystem Boundary Hygiene:** Trading infrastructure (`noesis`, `native-agent-stack/.github`, broker ports, market data) must stay strictly isolated from non-trading studio, learning, and personal repositories (`0` trading/broker bleed in `noesis-atelier` or Shared Global Layer-A).
2. **Proportional Governance Overhead:** Applying heavy multi-agent `.claude/agents`, `.codex/agents`, `opencode.json`, `6/6` MCP boilerplate, `orca.yaml`, and `ast-grep` rulesets uniformly to simple two-file utility repositories creates needless maintenance churn without adding signal.

## Decision Outcome

1. **Strict Three-Layer / Two-Ecosystem Isolation Boundary:**
   - **Shared Global Layer-A (`SOTA Harness Foundation`):** Strictly domain-neutral workstation charter (`CHARTER.md`), shared core skills, `codebase-memory-mcp`, `xerj`, `mise`, `uv`, `prek`, `ruff`, `ty`, `ast-grep`, `gitleaks`, `zizmor`, `orca`, and `seathatflowsinourveins/sota-harness` (`0` trading bleed, `0` TouchDesigner domain bleed; `mac-sota-ecosystem` and `agy-sota-convergence` archived 2026-12-22).
   - **Ecosystem 1 — Main Trading Ecosystem (Isolated):** `seathatflowsinourveins/noesis`, `native-agent-stack/.github`, `market-data/`, `upstream/`, and cold `tier0-quant`.
     - **Sole Ecosystem 2 Interface:** One-way Point-in-Time (PIT) JSON export conforming to `tier0.conviction-universe-rank.v1` (`<= 2026-10-15`), `MAC_BROKER_PORTS=0`.
   - **Ecosystem 2 — Non-Trading Personal, Studio & Research Ecosystem (`noesis-atelier` + Air-Gapped Vaults):** Divided by visibility (`Tier-1 Public` vs `Tier-2 Private` + `Air-Gapped Local-Only`) AND governed proportionally via three harness profiles (`light`, `standard`, `advanced`).

2. **Proportional Harness Profiles (`light | standard | advanced`):**
   - **`Tier-Light` (`--profile light`):** Lean few-line `AGENTS.md`, `CLAUDE.md -> @AGENTS.md`, `GEMINI.md -> AGENTS.md`, `justfile`, `.pre-commit-config.yaml` (`prek`), `.gitleaks.toml`, `UPSTREAM.md`, `upstream-map.toml`, and minimal smoke test — **zero** multi-agent worker directories, MCP configs, `orca.yaml`, or `ast-grep` boilerplate.
     - *Repositories:* `noesis-atelier/nas-ops`, `noesis-atelier/phoyo`.
   - **`Tier-Standard` (`--profile standard`):** Clean multi-runtime AAIF root, `mise.toml`, `UPSTREAM.md`, `upstream-map.toml`, `UPSTREAM_SKILLS_LOCK.json`, domain test suite (`pytest`/`ruff` or `npm test`), `just check`, `prek`, `gitleaks`, and MADR `docs/adr/CATALOG.md` (with CI workflow for Tier-1 public repos).
     - *Repositories:* `noesis-atelier/week9-pixel-studio`, `noesis-atelier/week10-sound-studio`, `noesis-atelier/week11-sound-lab`, `noesis-atelier/librarium`, `noesis-atelier/librarium-course`.
   - **`Tier-Advanced` (`--profile advanced`, default):** Full LLM-Native workflow foundation — project-local `.agents/` plugins/skills, `6/6` stdio MCP parity, `3/3` generated runtime workers, `ast-grep` (`sgconfig.yml` + `rules/`), `orca.yaml` (`1.4.315`), `zizmor`/`gitleaks`, eval harnesses, and compounding loop.
     - *Repositories:* `noesis-atelier/td-studio`, `noesis-atelier/compounding-research`, `noesis-atelier/illustration-studio`, plus air-gapped local-only `private-research/ai-systems-lab`, `private-research/systems-design-lab`, and `Personal/studio` (alongside `noesis-atelier/.github` as org control plane).

3. **Scaffold Generator Support (`scripts/scaffold_tier0_repo.py`):**
   - Add `--profile {light,standard,advanced}` (defaulting to `advanced` for full backward compatibility).

## Consequences

- `0` trading or broker-port (`4001`, `4002`, `7496`, `7497`) contamination across Shared Layer-A or Ecosystem 2.
- Every `noesis-atelier` and air-gapped repository satisfies local security/hygiene gates (`prek`, `gitleaks`, `just check`) proportional to its actual runtime complexity.

## Verification

- `python3 -m unittest discover -s tests -v` (covering `light`, `standard`, and `advanced` scaffold profiles across all 4 overlays)
- `just check` (`ruff check .`, `ruff format --check`, `ast-grep scan`, `zizmor --strict-collection --offline .github/workflows/`, `gitleaks dir --redact .`, `--validate-manifest`)
