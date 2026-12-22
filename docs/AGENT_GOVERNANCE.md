# Studio Org Agent & Overlay Governance (`noesis-atelier/.github`)

Canonical reference relocated from `AGENTS.md` to preserve strict prompt-budget discipline (`<= 45L / <= 1,600c / 0 <!--`).

- **7 Active Runtimes:** Antigravity, Codex, Claude Code (`CLAUDE.md -> @AGENTS.md`), Gemini CLI (`GEMINI.md -> AGENTS.md`), OpenCode (`2.4.3`), Orca (`1.4.315`), `pi`. Retired `omp`/`qmd`/`omc`/`omx`/`muse`/`dsh` excluded; pinned loopback `omniroute@3.8.54` allowed per owner intent.
- **Two-Tier Hybrid Boundary (`ADR-0001` & `ADR-0002`):**
  - **Tier 1 (`PUBLIC`, Unlimited Free CI):** `noesis-atelier/.github`, `noesis-atelier/compounding-research`, `week9-pixel-studio`, `week10-sound-studio`, `week11-sound-lab` — zero secrets, zero local machine home paths, zero private account IDs, 40-char SHA-pinned Actions (`permissions: {}`, `step-security/harden-runner`, `zizmor --strict-collection --offline`, `gitleaks`).
  - **Tier 2 (`PRIVATE`, `0` Private Actions Burn):** `td-studio`, `illustration-studio`, `librarium`, `librarium-course`, `nas-ops`, `phoyo` — gated locally via `just check` and `prek run --all-files`.
  - **Air-Gapped Local-Only (`0` Remotes, `chmod 700`):** `ai-systems-lab`, `systems-design-lab`, `Personal/studio` (plus retained archived `0 KB` `noesis-atelier/ai-systems-lab` anti-squatting guard on GitHub).
- **SPDX OSI Firewall:** Only OSI-approved licenses (`MIT`, `Apache-2.0`, `BSD-3-Clause`, `BSD-2-Clause`, `ISC`, `MPL-2.0`, `NCSA`, `GPL-3.0`, `AGPL-3.0`, `LGPL-2.1`, `LGPL-3.0`) enter domain overlays; `BSL*`, `BUSL*`, `ELv2`, `NOASSERTION`, `NONE`, `CC0-1.0`, `CC-BY-SA-4.0`, and non-commercial weights are rejected. Bounded personal-workspace exceptions (org scope pending owner confirmation): `just` (`CC0-1.0`, `sota-harness` `ADR-0001`) and `xerj` prebuilt binary (proprietary model crates since `rc.101`, source `Apache-2.0`, `sota-harness` `ADR-0006`).
- **Agent & MCP Parity:**
  - Zero custom in-repo hooks or retired shim dirs: `.codex/hooks.json`, `.claude/CLAUDE.md`, `.claude/rules`, `.omp`, `.omp/hooks*`, `.omp/mcp.json`, and `.omc` are banned.
  - `3/3` active runtime worker parity: `.codex/agents/*.toml` and `opencode.json` `agents` are generated from `.claude/agents/*.md` via `just sync-workers` (`python3 scripts/scaffold_tier0_repo.py --sync-workers .`) — never hand-edited.
  - `6/6` stdio MCP parity across `.mcp.json`, `.claude/settings.json`, `.codex/config.toml`, `.gemini/settings.json`, `opencode.json`, and `.pi/mcp.json` (`codebase-memory` + `xerj`) with zero global leaks.
