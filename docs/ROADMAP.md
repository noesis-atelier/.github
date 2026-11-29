# Tier-0 Ecosystem Convergence Roadmap

**Last Verified:** `2026-11-29`  
**SSOT Authority:** `seathatflowsinourveins/noesis` (`AGENTS.md`, `PHILOSOPHY_COMPOUNDING_MANIFEST.json`) + `native-agent-stack/.github` (`ECOSYSTEM_ORG_MANIFEST.json`) + `seathatflowsinourveins/mac-sota-ecosystem` (`MAC_SOTA_CONVERGENCE_MANIFEST.json`).

---

## Wave A — Core Control Plane, Harness & Sovereignty (Completed)

- **`native-agent-stack/.github` (PR `#27`, `4dd1382c` — MERGED):** Promoted `noesis`, `mac-sota-ecosystem`, and `agy-sota-convergence` into active governance; purged legacy `quantstats`/`vectorbt` pins from `UPSTREAM.md` and `upstream-map.toml`; closed CodeQL Alert `#2` (`fixed`).
- **Archived Actions Firewall:** Disabled GitHub Actions (`actions/permissions.enabled=false`) across `10/10` archived legacy/superseded repos (`8` `native-agent-stack/*` + `tier0-quant` + `sota-research-convergence`).
- **`seathatflowsinourveins/agy-sota-convergence` (PR `#3` — MERGED):** Aligned `agy 1.5.20` parity across `manifest/compounding_manifest.v2.json` and clean-install checks (`18/18` manifest checks, `83/83` tests).
- **`seathatflowsinourveins/mac-sota-ecosystem` (Cloned & Hardened):** `sha_pinning_required=true`, `protect-main` ruleset `#28352960` active, `just check` (`50/50`), `just security` (`0` findings), `MAC_BROKER_PORTS=0`, `fnox@1.50.0` + `age@1.3.2` + `~/.agents/CHARTER.md` installed (`just doctor` `PASS=29`), registered in Orca (`0b0d95fb-...`) and `codebase-memory-mcp` (`11` indexed projects).
- **`studio-org-dot-github` (Staged Locally):** Created clean staging control plane (`644`-star SPDX OSI firewall audit: `537` OSI / `107` excluded across 4 domain overlays; SHA-pinned reusable `.github/workflows/`; `scripts/scaffold_tier0_repo.py` single-command Tier-0 generator; `just check` + `zizmor` + `gitleaks` exit `0`).

---

## Wave B — Research-to-Trading Conviction & Lossless Auto-Leverage (In Final Verification)

- **`seathatflowsinourveins/noesis` PR `#104` (`ADR-0035`) — MERGED (`91f4fbe`):**
  - Typed `tier0.conviction-universe-rank.v1` contract (`src/tier0_sota/conviction.py`) enforcing PIT (`sec_accepted_ns <= as_of_ns`, `<= 2026-10-15`), blending research conviction with live scanner scores (`tv_watchlist_sync_payload.json`), and routing Two-Stage Lossless Auto-Leverage (Stage 1 `2x`/`3x` ETF proxies + Stage 2 vol-targeted margin with crash/regime de-levering `<= 1.0x`, capped strictly inside `risk.py` `$500` budget and fail-closed Gate-1 L1 markout).
  - Immutable `src/tier0_sota/risk.py` SHA-256 preserved (`ad8071dcd4196c4c529c02107114ebfdda6692bc9d7c220031f1b19ea3e4d847`), `live_execution_enabled == False`.
- **`noesis-atelier/compounding-research` (`b6cd4d6` — GREEN CI):**
  - Upgraded to Tier-0 v2 any-topic 7-plane engine (`bash scripts/check.sh` `13/13`, `414/414` tests, `0` banned `.claude/rules/`, zero `tier0-quant` refs, CI run `46319143361` `completed/success`) with PIT-strict `scripts/export_conviction_rank.py` emitting `tier0.conviction-universe-rank.v1`.

---

## Wave C — `noesis-atelier` Org Onboarding & Legacy Archival (Completed)

1. **Tier-1 Public Open-Core (All 5 Green CI & Rulesets Active):**
   - `noesis-atelier/.github` (`6232ae6`), `compounding-research` (`b6cd4d6`), `week9-pixel-studio` (`32cd7c4`), `week10-sound-studio` (`5038266`), `week11-sound-lab` (`8b1b5d8`).
2. **Tier-2 Private Vault (`actions/permissions.enabled=false`, Local `prek` + `just check`):**
   - `td-studio` (`093e49f` synced from `128c608`), `librarium` (`e8d6b0a`), `librarium-course` (`680e20b`), `nas-ops` (`c4cd4e5`), `phoyo` (`0ac578a`).
3. **Air-Gapped Local-Only & Legacy Firewall:**
   - `Personal/studio`, `ai-systems-lab` (`d86c783`), and `systems-design-lab` (`41d6813`) stay local-only (`chmod 700`, `0` remotes, `.git/hooks/pre-push` enforced).
   - Superseded `seathatflowsinourveins/{week9-pixel-studio,week10-sound-studio,week11-sound-lab,librarium,librarium-course,nas-ops,phoyo}` archived with Actions disabled (and legacy PR branches backed up under `legacy/pr-2-*` on `noesis-atelier`).

---

## Wave D — Continuous Compounding & Mac/Noesis Parity Steady State

- **Noesis Heavy Compute -> Paper -> Merit-Gated Tier 3:** Run pre-wall `Sim` 6-gate falsification (including L1 markout + financing/ETF variance decay) on `conviction_potential_universe.json` -> `4`-account Paper Farm (`IBKR :4002` + `Alpaca Paper`) -> Half-Auto TV (`Tier 2`) -> `Tier 3` only when `merit.py` Key A + `LIVE_EXECUTION_ENABLED` Key B both hold.
- **Mac `just doctor` 100% Parity:** Align `~/.agents/CHARTER.md` symlinks cleanly across Mac CLI runtimes and set `NOESIS_TAILSCALE_HOST=noesis.tail3224ad.ts.net` for `noesis_dispatch.sh` + local OmniRoute fallback.
