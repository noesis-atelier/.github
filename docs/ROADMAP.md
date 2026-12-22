# Tier-0 Ecosystem Convergence Roadmap

**Last Verified:** `2026-12-22` (historical wave notes below retain original completion dates)  
**SSOT Authority:** `seathatflowsinourveins/noesis` (`AGENTS.md`, `PHILOSOPHY_COMPOUNDING_MANIFEST.json`) + `native-agent-stack/.github` (`ECOSYSTEM_ORG_MANIFEST.json`, `fff892d4`) + `seathatflowsinourveins/sota-harness` (`d319f44`; `mac-sota-ecosystem` and `agy-sota-convergence` archived `2026-12-22`).

---

## Wave A — Core Control Plane, Harness & Sovereignty (Completed)

- **`native-agent-stack/.github` (PR `#27`, `4dd1382c` — MERGED):** Promoted `noesis`, `mac-sota-ecosystem`, and `agy-sota-convergence` into active governance; purged legacy `quantstats`/`vectorbt` pins from `UPSTREAM.md` and `upstream-map.toml`; closed CodeQL Alert `#2` (`fixed`).
- **Archived Actions Firewall:** Disabled GitHub Actions (`actions/permissions.enabled=false`) across `10/10` archived legacy/superseded repos (`8` `native-agent-stack/*` + `tier0-quant` + `sota-research-convergence`).
- **`seathatflowsinourveins/agy-sota-convergence` (PR `#3` + PR `#6` + PR `#8` `76df7601` — MERGED):** Aligned `agy 1.5.20` parity, retired global shims (`omp`, `qmd`, `omc`, `omx`, `muse`, `dsh`) + `^com\.mac-sota\.` LaunchAgents fail-closed, and restored pinned passwordless loopback `omniroute@3.8.54` (`127.0.0.1:20128`) per Rule 4 owner intent (`18/18` manifest checks, `84/84` tests).
- **`seathatflowsinourveins/mac-sota-ecosystem` (`669a0604`, PR `#15` `4c3c74c5` + PR `#16` — MERGED):** `sha_pinning_required=true`, `protect-main` ruleset `#28352960` active, `52/52` pytest & `just doctor` `PASS=32 WARN=0 FAIL=0`, `MAC_BROKER_PORTS=0`.

---

## Wave B — Research-to-Trading Conviction & Lossless Auto-Leverage (Completed)

- **`seathatflowsinourveins/noesis` (`5a59ce27`, incl. PR `#104` `ADR-0035` + Wave D bridge & DSPy diskcache guard):**
  - Typed `tier0.conviction-universe-rank.v1` contract (`src/tier0_sota/conviction.py`) + Wave D `definitions.py` / `research.py` / `live/merit.py` bridge + `enable_disk_cache=False` hardening.
  - Immutable `src/tier0_sota/risk.py` SHA-256 preserved (`ad8071dcd4196c4c529c02107114ebfdda6692bc9d7c220031f1b19ea3e4d847`), `live_execution_enabled == False`.
- **`noesis-atelier/compounding-research` (`05184e72`, `ADR-0009` — GREEN CI):**
  - Shared `sota_lab_runner` (`src/sota_lab_runner/campaign.py`) extracted under `ADR-0009` alongside PIT-strict `scripts/export_conviction_rank.py` (`tier0.conviction-universe-rank.v1`).

---

## Wave C & D — `noesis-atelier` Cross-Org Reusable CI & Private Lab Consolidation (Completed)

1. **Tier-1 Public Open-Core (All 5 Green CI & Rulesets Active):**
   - `noesis-atelier/.github` (`7bc1bda4` + Wave G manifest sync), `compounding-research` (`60024a99`, PR `#2` `ADR-0010`), `week9-pixel-studio` (`9a9c23a5`, PR `#4`), `week10-sound-studio` (`8916642a`), `week11-sound-lab` (`522f263c`).
2. **Tier-2 Private Vault (`6` Repos, `actions/permissions.enabled=false`, Local `prek` + `just check` Parity):**
   - `td-studio` (`a10a63e` — Tier-Advanced plugin + `23` SHA-256 locked skills + `ast-grep` + `394` tests), `illustration-studio` (`72bb302`, Orca ID `f9b252c3-b41f-40e3-9769-37d1f26c338c`, `2` locked domain skills, `4/4` tests), `librarium` (`752668de`), `librarium-course` (`f562603d`), `nas-ops` (`fdf38c67`), `phoyo` (`3dcf8304`).
3. **Air-Gapped Local-Only & Legacy Firewall (`0` Remotes, `chmod 700`):**
   - `private-research/ai-systems-lab` (`0960168`) and `private-research/systems-design-lab` (`701acee`) upgraded onto `ADR-0009` `sota_lab_runner` (`compounding-research@05184e72`), passing `[ALL 12 ISOLATED GATES PASSED]`.
   - `Personal/studio` hardened with `dspy.configure_cache(enable_disk_cache=False, enable_memory_cache=True)` (`[ALL 12 STUDIO GATES PASSED]`).

---

## Wave G — Tri-Lane Trading Research, `illustration-studio` & Tier-2 Parity (Completed)

- **`noesis-atelier/compounding-research` (`60024a99`, PR `#2` — MERGED):** Added `ADR-0010` tri-lane Track-A architecture (`Lane T1` `topics/trading-technical-microstructure/`, `Lane T2` `topics/trading-market-incentives/`, `Lane T3` `topics/trading-non-market-catalysts/`), offline Marimo notebook `notebooks/trading_tri_lane_research.py` (`marimo check --strict`, PIT `<= 2026-10-15`, `tier0.conviction-universe-rank.v1` export), `src/sota_convergence/` `+0` LOC (`1,197/1,200`), `10/12` ADRs, manifest `sha256=e65f3db40d22fb4f03266350f22b141b754f8d2811e9b300c896fc0f8a6dae8d`, `13/13` gates (`412 passed, 6 skipped`).
- **`noesis-atelier/week9-pixel-studio` (`9a9c23a5`, PR `#4` — MERGED):** Fixed macOS/CI `npm test` (`176/176` passing without mutating tracked files, `4/4` CI green, `zizmor 0`, `gitleaks 0`).
- **Tier-2 Private `just check` + `prek` Parity (`6/6` Private Vaults):** Upgraded `td-studio` (`a10a63e`, `23` locked skills + `394 passed`), created `noesis-atelier/illustration-studio` (`72bb302`, `2` locked skills + `4/4` unittest + `just skills-eval` PASS), and verified `prek` hook + `just check` green across `librarium` (`752668de`, `28` pytest), `librarium-course` (`f562603d`, `29` pytest), `nas-ops` (`fdf38c67`, `7` unittest), and `phoyo` (`3dcf8304`, `7` unittest).

---

## Wave H — Two-Ecosystem Isolation & Proportional Harness Profiles (`ADR-0002`)

- **`noesis-atelier/.github` (`ADR-0002` — Two-Ecosystem Isolation & Proportional Harness Profiles):**
  - Codified strict 3-layer isolation (`Shared Global Layer-A` / `Ecosystem 1` Trading with one-way PIT JSON `tier0.conviction-universe-rank.v1 <= 2026-10-15` / `Ecosystem 2` Non-Trading Studio & Research) in `docs/adr/ADR-0002-two-ecosystem-isolation-and-proportional-harness-profiles.md` and `docs/WORKSPACE_TOPOLOGY.md`.
  - Registered `two_ecosystem_boundary` and `harness_profiles` (`light`, `standard`, `advanced`) in `STUDIO_ORG_MANIFEST.json`, and extended `scripts/scaffold_tier0_repo.py` with `--profile {light,standard,advanced}`.

---

## Wave I & J — Full Landscape Convergence, Dependabot Closure & Dual Control-Plane Seal (Completed)

- **`0` Open PRs Across `noesis-atelier` (`15/15` `librarium*` Dependabot PRs Closed):**
  - `librarium` (`3be74faf`, PR `#2`–`#10` resolved via consolidated verified `uv.lock`) & `librarium-course` (`5e9a6d0c`, PR `#2`–`#7` resolved, `zizmor 0`, `gitleaks 0`).
- **Proportional Profile Compliance Verified Across All Active Repos (`0` Trading Bleed):**
  - **`Tier-Light`:** `nas-ops` (`dcc0c4ed`), `phoyo` (`3dcf8304`).
  - **`Tier-Standard`:** `week9-pixel-studio` (`84aed64d`, PR `#5`), `week10-sound-studio` (`5e51fbef`, PR `#4`), `week11-sound-lab` (`74e1d790`, PR `#4`), `librarium` (`3be74faf`), `librarium-course` (`15b3547c`).
  - **`Tier-Advanced`:** `td-studio` (`ee1a17a2`), `compounding-research` (`d35605e8`, PR `#5`), `illustration-studio` (`90e65fc7`), plus local air-gapped vaults (`remotes = 0`, `chmod 700`, executable `pre-push`, `3/3` domain specialists, `12/12` gates): `ai-systems-lab` (`aabfda8d`), `systems-design-lab` (`ecc17586`), `Personal/studio` (`fbb862c5`).
- **Dual Control-Plane Seal (Wave J Baseline):** Superseded in Wave K below; historical Wave J closed alongside `seathatflowsinourveins/noesis`, `mac-sota-ecosystem`, `agy-sota-convergence`, and `opencode` `2.4.3`.

---

## Wave K — Post-Wave-J SOTA Finalization & Clean Control-Plane Parity (M1–M3, Completed `2026-11-30`)

- **Orca & Legacy Surface Cleanup (M1):** Removed dangling legacy Orca setups (`tier0-quant`, `sota-research-convergence`) leaving `18/18` active Orca repos (`0` hidden); retired dirty `td-phases-fable` worktree cleanly, purged orphan CBM project `Users-noeron-orca-workspaces-td-studio-td-phases-fable` (`18` live CBM projects, `0` vaults), and coordinated `noesis` PR `#123` (`212a622a`) -> PR `#125` (`abc4f2aa`).
- **Global Layer-A & Ecosystem 1 Finalization (`2026-11-30`):**
  - `seathatflowsinourveins/noesis` (`79f3deed`, PR `#134` — MERGED): `AGENTS.md` trimmed to `11L/1355c/0 <!--`, `risk.py` SHA-256 `ad8071dc...` immutable, `live_execution_enabled=False`, `MAC_BROKER_PORTS=0`.
  - `seathatflowsinourveins/agy-sota-convergence` (`fc1349f5`, PR `#11` — MERGED): `OpenCode 2.4.3` parity, `prek.toml`, untracked `uv.lock` ignored, `18/18` manifest, `15/15` checks, `14/14` `prek`, `audit_ecosystem_hygiene.py --strict` `0` findings, `85/85` tests, `agy-compounding-sentinel` synced, `xerj :9200` `fresh`.
  - `seathatflowsinourveins/mac-sota-ecosystem` (`8ee2df59`, PR `#20` — MERGED): `ADR-0006` Layer-A/Layer-B isolation clarified vs `noesis-atelier/.github` `ADR-0002`, `just doctor` `PASS=37 WARN=0 FAIL=0`, `55 passed`, `xerj :9200` `fresh`.
  - `native-agent-stack/.github` (`fff892d4`, PR `#50` — MERGED): Added SHA-pinned `.pre-commit-config.yaml` (`prek` parity), clarified cross-org `ADR-0002` boundary, synced `ECOSYSTEM_ORG_MANIFEST.json`, `xerj :9200` `fresh`.
- **Ecosystem 2 & Air-Gapped Vaults Finalization (M2–M3):**
  - `compounding-research` (`83404715`, PR `#6`–`#8`), `td-studio` (`b7b5ed44`, `AGENTS.md` `14L/1363c/0 <!--`, `ty 0.0.113` synced across main + `td-ecosystem-lead` + `td-sota-loop`, `444` tests), `illustration-studio` (`90e65fc7`), `week9-pixel-studio` (`dec0ad78`), `week10-sound-studio` (`cd19a4d5`), `week11-sound-lab` (`48c514a5`), `librarium` (`fd35731c`), `librarium-course` (`cbc88d39`, legacy `.agents/skills/README.md` removed), `nas-ops` (`dcc0c4ed`, `Tier-Light`), `phoyo` (`3dcf8304`, `Tier-Light`), `Personal/studio` (`fbb862c5`, `PRIVACY_ISOLATION.md` `2 server` parity), `ai-systems-lab` (`38b4097a`), `systems-design-lab` (`91731793`).
  - Documented retained archived `0 KB` `noesis-atelier/ai-systems-lab` GitHub private repo as an intentional anti-squatting / anti-push guard alongside `3/3` air-gapped local vaults (`perm=700`, `remotes=0`).
  - Verified **`18/18` executable `prek` parity**, **`0` open PRs across `14/14` non-`noesis` active GitHub repos** (while `seathatflowsinourveins/noesis` coordinates with its paired remote host PR stream), and **`3/3` worker parity** in `noesis-atelier/.github` (`AGENTS.md` & scaffold template `<= 45L / <= 1,600c / 0 <!--`).

---

## Wave L — Consolidated Reading & Learning Harness (`noesis-atelier/study-harness`, Completed `2026-11-30`, Synced `2026-12-02`)

- **`noesis-atelier/study-harness` (`d0a90ef4`, `Tier-2 PRIVATE`, `Tier-Advanced`, `illustration-learning` overlay, `actions/permissions.enabled=false`) & `noesis-atelier/week12-text-studio` (`97b7342b`, `Tier-1 PUBLIC`, `Tier-Standard`, `https://noesis-atelier.github.io/week12-text-studio/`):** Landed and synced (`2026-12-02`) the consolidated private Ecosystem 2 bilingual reading, diagramming, W3C PWA (`study-harness-v13` / `week12-text-studio-v13` SW stale-tab recovery), `/` (`index.html`) = `week12-studio.html` Single-HTML SSOT + `portable.html` + `MANIFEST.json`, bilingual 8-component assignment guide + editable EN/中文 starters, Classic Reading Room (`reader.html` / `week12-reader.html`), and `17`-page `/portal/` Zensical multi-page portal & Readest EPUB3 showcase for mobile/iPad HTTPS reading (`MAC_BROKER_PORTS=0`, zero Ecosystem 1 or sibling mutation).
- **Converged SOTA Stack & Manifest:** Unified `zensical` (`0.1.4`), `marimo` (`0.26.0`), `markitdown` (`0.1.9`), `trafilatura` (`2.4.0`), `crawl4ai` (`0.9.6`), `yt-dlp` (`2026.11.23`), PEP 723 `docling` (`2.155.0`), `d2` (`0.10.0`), `mmdc` (`12.2.0`), `typst` (`0.15.1`) + `cetz`, `genanki` + `fsrs` (`6.3.4`), `Obsidian` (`1.15.1`), `Readest` (`0.12.26`), `Anki` (`26.09.4`), and `Zotero` (`10.0.9`); `CONSOLIDATION_MANIFEST.json` unifies all `8` Ecosystem 2 repos (`515` links checked, `57` internal links).
- **Applied Week 12 Study Package (`Homework-Mimi-04`):** Grounded reading/prompt guides, 8-component assignment guide + editable EN/中文 starters, `14` dark SVGs (plus `8` inline `<figure class="full-plate">` plates in `week12-studio.html`), offline `p5@2.3.4` + `ml5@1.4.0` studio with Tab 5 Modern LLM Lab, Marimo lab, Typst PDF, Obsidian note + canvas, `17`-page `/portal/`, `19`-XHTML `14`-SVG Readest EPUB3, and `32`-note / `47`-card FSRS-6 `.apkg` alongside `147/147` E2E tests, `80/80` unit/smoke, `14/14` + `15/15` JS tests, `19/19` Orca/CBM/`prek` parity, and `MAC_BROKER_PORTS=0`.
