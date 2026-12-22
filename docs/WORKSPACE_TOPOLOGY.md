# Workspace Topology & Two-Ecosystem Isolation Architecture

**Authority:** [ADR-0002](adr/ADR-0002-two-ecosystem-isolation-and-proportional-harness-profiles.md) · [`STUDIO_ORG_MANIFEST.json`](../STUDIO_ORG_MANIFEST.json)

## 1. Boundary Overview

```text
+------------------------------------------------------------------------------+
| Shared Global Layer-A: Domain-Neutral SOTA Harness Foundation                |
| CHARTER.md · core skills · codebase-memory-mcp · xerj · mise · uv · prek     |
| ruff · ty · ast-grep · gitleaks · zizmor · orca 1.4.315                      |
| sota-harness  (L0-L10 SSOT; 0 trading bleed, 0 TD bleed)                     |
+--------------------------------------+---------------------------------------+
                                       |
         +-----------------------------+-----------------------------+
         |                                                           |
         v                                                           v
+----------------------------------------+   +---------------------------------+
| Ecosystem 1: Trading (Isolated)        |   | Ecosystem 2: Studio & Research  |
| - seathatflowsinourveins/noesis        |   | - noesis-atelier/* (T1 & T2)    |
| - native-agent-stack/.github           |   | - Air-Gapped Local Vaults       |
| - market-data/, upstream/, tier0-quant |   |   (0 remotes, chmod 700)        |
+--------------------+-------------------+   +----------------+----------------+
                     |                                        ^
                     | One-way PIT JSON ONLY                  |
                     | tier0.conviction-universe-rank.v1      |
                     | (<= 2026-10-15, MAC_BROKER_PORTS=0)    |
                     +----------------------------------------+
```

## 2. Shared Global Layer-A (`SOTA Harness Foundation`)

- Strictly domain-neutral workstation bootstrap and hygiene verification.
- Contains **zero** trading broker ports (`4001`, `4002`, `7496`, `7497`), strategy symbols, or TouchDesigner-specific node/MCP bindings.
- Maintained in `seathatflowsinourveins/sota-harness` (`mac-sota-ecosystem` and `agy-sota-convergence` archived 2026-12-22).

## 3. Ecosystem 1 — Main Trading Ecosystem (Isolated)

- Repositories & directories: `seathatflowsinourveins/noesis`, `native-agent-stack/.github`, `market-data/`, `upstream/`, and cold `tier0-quant`.
- Cross-boundary interaction with Ecosystem 2 is limited exclusively to a read-only, schema-versioned one-way PIT JSON artifact (`tier0.conviction-universe-rank.v1`, PIT `<= 2026-10-15`) with `MAC_BROKER_PORTS=0`.

## 4. Ecosystem 2 — Non-Trading Personal, Studio & Research (`noesis-atelier` + Air-Gapped Vaults)

### Two-Tier Org Visibility & CI Split (ADR-0001)

| Tier | Visibility | GitHub Actions Policy | Repositories |
|---|---|---|---|
| **Tier 1** | `PUBLIC` | Unlimited free CI (`40-char` SHA-pinned workflows + `protect-main`) | `.github`, `compounding-research`, `week9-pixel-studio`, `week10-sound-studio`, `week11-sound-lab`, `week12-text-studio` |
| **Tier 2** | `PRIVATE` | Actions disabled (`0` private minutes burn; local `prek` + `just check`) | `td-studio`, `librarium`, `librarium-course`, `illustration-studio`, `study-harness`, `nas-ops`, `phoyo` |
| **Air-Gapped** | Local-only | `0` git remotes, `chmod 700`, executable `.git/hooks/pre-push`, local gates | `Personal/studio`, `private-research/ai-systems-lab`, `private-research/systems-design-lab` *(Note: `noesis-atelier/ai-systems-lab` on GitHub is a retained archived `0 KB` private empty anti-squatting/anti-push guard)* |

### Proportional Harness Profiles (ADR-0002)

| Profile | Boilerplate Scope | Repositories |
|---|---|---|
| **`Tier-Light`** (`--profile light`) | Concise few-line `AGENTS.md`, `CLAUDE.md -> @AGENTS.md`, `GEMINI.md -> AGENTS.md`, `justfile`, `.pre-commit-config.yaml` (`prek`), `.gitleaks.toml`, `UPSTREAM.md`, `upstream-map.toml`, minimal smoke test | `noesis-atelier/nas-ops` (`dcc0c4ed`), `noesis-atelier/phoyo` (`3dcf8304`) |
| **`Tier-Standard`** (`--profile standard`) | Multi-runtime root, `mise.toml`, `UPSTREAM.md`, `upstream-map.toml`, `UPSTREAM_SKILLS_LOCK.json`, domain tests (`ruff`/`pytest` or `npm test`), `just check`, `prek`, `gitleaks`, `docs/adr/CATALOG.md` | `noesis-atelier/week9-pixel-studio` (`dec0ad78`), `noesis-atelier/week10-sound-studio` (`cd19a4d5`), `noesis-atelier/week11-sound-lab` (`48c514a5`), `noesis-atelier/week12-text-studio` (`97b7342b`), `noesis-atelier/librarium` (`fd35731c`), `noesis-atelier/librarium-course` (`cbc88d39`) |
| **`Tier-Advanced`** (`--profile advanced`) | Full native-LLM plugin, project-local MCP parity (`6/6`), generated workers (`3/3`), custom skills, `ast-grep` rules (`rules/`), `orca.yaml` (`1.4.315`), `zizmor`, evals, compounding loop | `noesis-atelier/td-studio` (`b7b5ed44`), `noesis-atelier/compounding-research` (`83404715`), `noesis-atelier/illustration-studio` (`90e65fc7`), `noesis-atelier/study-harness` (`d0a90ef4`), `private-research/ai-systems-lab` (`38b4097a`, `remotes = 0`), `private-research/systems-design-lab` (`91731793`, `remotes = 0`), `Personal/studio` (`fbb862c5`, `remotes = 0`) (plus `noesis-atelier/.github` control plane) |

## 5. Wave K Verification Summary (`2026-11-30`; Amended `2026-12-22`)

- *(Amendment `2026-12-22`:)* Active repositories span `noesis-atelier/*` + `seathatflowsinourveins/{sota-harness,noesis}` + `native-agent-stack/.github`; `mac-sota-ecosystem` and `agy-sota-convergence` archived `2026-12-22`.
- **`0` trading/broker bleed** across Shared Layer-A (`sota-harness@d319f44` as of `2026-12-22`) and Ecosystem 2 (`noesis-atelier/*` + air-gapped vaults); `native-agent-stack/.github` (`fff892d4`) `ADR-0002` (Peer Bus) stays disjoint from `noesis-atelier/.github` `ADR-0002`.
- **`18/18` `prek` hook parity** (`executable .git/hooks/pre-commit`), `18` live CBM projects (`0` air-gapped vaults, `0` deleted worktrees after purging orphan `td-phases-fable`), and retained archived `0 KB` `noesis-atelier/ai-systems-lab` anti-squatting guard documented.
- **Wave L (`2026-11-30`, synced `2026-12-02`):** Landed and synced `noesis-atelier/study-harness` (`d0a90ef4`, `Tier-2 PRIVATE`, `Tier-Advanced`, `actions/permissions.enabled=false`) and public GitHub Pages showcase `noesis-atelier/week12-text-studio` (`97b7342b`, `Tier-1 PUBLIC`, `Tier-Standard`, `https://noesis-atelier.github.io/week12-text-studio/`) with `/` (`index.html`) = `week12-studio.html` Single-HTML SSOT + `portable.html` + sealed `MANIFEST.json`, bilingual 8-component assignment guide + editable EN/中文 starters, `/portal/` Zensical multi-page portal, Classic Reading Room (`reader.html` / `week12-reader.html`), Readest EPUB3, `32`-note / `47`-card FSRS-6 `.apkg`, Modern LLM foundations, W3C PWA (`week12-text-studio-v13` / `study-harness-v13` SW stale-tab recovery), and portable device HTTPS access (`MAC_BROKER_PORTS=0`).
