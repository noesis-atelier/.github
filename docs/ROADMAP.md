# Tier-0 Ecosystem Convergence Roadmap

**Last Verified:** `2026-11-29`  
**SSOT Authority:** `seathatflowsinourveins/noesis` (`AGENTS.md`, `PHILOSOPHY_COMPOUNDING_MANIFEST.json`) + `native-agent-stack/.github` (`ECOSYSTEM_ORG_MANIFEST.json`) + `seathatflowsinourveins/mac-sota-ecosystem` (`MAC_SOTA_CONVERGENCE_MANIFEST.json`).

---

## Wave A — Core Control Plane, Harness & Sovereignty (Completed)

- **`native-agent-stack/.github` (PR `#27`, `4dd1382c` — MERGED):** Promoted `noesis`, `mac-sota-ecosystem`, and `agy-sota-convergence` into active governance; purged legacy `quantstats`/`vectorbt` pins from `UPSTREAM.md` and `upstream-map.toml`; closed CodeQL Alert `#2` (`fixed`).
- **Archived Actions Firewall:** Disabled GitHub Actions (`actions/permissions.enabled=false`) across `10/10` archived legacy/superseded repos (`8` `native-agent-stack/*` + `tier0-quant` + `sota-research-convergence`).
- **`seathatflowsinourveins/agy-sota-convergence` (PR `#3` + PR `#6` `9c6a8f9` — MERGED):** Aligned `agy 1.5.20` parity and retired global shims (`omp`, `qmd`, `omniroute`, `omc`, `omx`, `muse`, `dsh`) + `^com\.mac-sota\.` LaunchAgents fail-closed (`18/18` manifest checks, `84/84` tests).
- **`seathatflowsinourveins/mac-sota-ecosystem` (Hardened):** `sha_pinning_required=true`, `protect-main` ruleset `#28352960` active, `MAC_BROKER_PORTS=0`.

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
   - `noesis-atelier/.github` (`f5e09ab` + Wave F `omp`/`omniroute` retirement), `compounding-research` (`05184e72`), `week9-pixel-studio` (`1d763806`), `week10-sound-studio` (`8916642a`), `week11-sound-lab` (`522f263c`).
2. **Tier-2 Private Vault (`actions/permissions.enabled=false`, Local `prek` + `just check`):**
   - `td-studio`, `librarium`, `librarium-course`, `nas-ops`, `phoyo`.
3. **Air-Gapped Local-Only & Legacy Firewall (`0` Remotes, `chmod 700`):**
   - `private-research/ai-systems-lab` (`0960168`) and `private-research/systems-design-lab` (`701acee`) upgraded onto `ADR-0009` `sota_lab_runner` (`compounding-research@05184e72`), passing `[ALL 12 ISOLATED GATES PASSED]`.
   - `Personal/studio` hardened with `dspy.configure_cache(enable_disk_cache=False, enable_memory_cache=True)` (`[ALL 12 STUDIO GATES PASSED]`).
