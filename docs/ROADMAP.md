# Tier-0 Ecosystem Convergence Roadmap

**Last Verified:** `2026-11-29`  
**SSOT Authority:** `seathatflowsinourveins/noesis` (`AGENTS.md`, `PHILOSOPHY_COMPOUNDING_MANIFEST.json`) + `native-agent-stack/.github` (`ECOSYSTEM_ORG_MANIFEST.json`) + `seathatflowsinourveins/mac-sota-ecosystem` (`MAC_SOTA_CONVERGENCE_MANIFEST.json`).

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
  - **`Tier-Light`:** `nas-ops` (`0f5c4acc`), `phoyo` (`3dcf8304`).
  - **`Tier-Standard`:** `week9-pixel-studio` (`84aed64d`, PR `#5`), `week10-sound-studio` (`5e51fbef`, PR `#4`), `week11-sound-lab` (`74e1d790`, PR `#4`), `librarium` (`3be74faf`), `librarium-course` (`5e9a6d0c`).
  - **`Tier-Advanced`:** `td-studio` (`94b12d1d`), `compounding-research` (`45f2b54f`, PR `#4`, `6/6` MCP parity + `3/3` specialist workers + `13/13` gates), `illustration-studio` (`6af84ac8`), plus local air-gapped vaults (`remotes = 0`, `chmod 700`, executable `pre-push`, `3/3` domain specialists, `12/12` gates): `ai-systems-lab` (`d10e312b`), `systems-design-lab` (`5630e1fe`), `Personal/studio` (`b84ccf75`).
- **Dual Control-Plane Seal:** Sealed Wave J commits alongside `seathatflowsinourveins/noesis` (`f280420f`), `mac-sota-ecosystem` (`809855d6`), `agy-sota-convergence` (`76df7601`), and `opencode` `2.4.3`.
