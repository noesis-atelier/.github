# Architecture Decision Record Catalog (`noesis-atelier/.github`)

Living MADR 4.0 Architecture Decision Record catalog for `noesis-atelier/.github` (Two-Tier Hybrid Public-CI & Private-Vault Org Boundary).

<!-- BEGIN:ADR_CATALOG -->
| ADR | Title | Status | Date | Primary Modules / Anchors |
|---|---|---|---|---|
| [ADR-0001](ADR-0001-two-tier-hybrid-org-and-spdx-overlays.md) | Two-Tier Hybrid Org Boundary, SPDX-OSI Starred Overlays & LLM-Native Tier-0 Project Scaffold | Accepted | 2026-11-29 | `STUDIO_ORG_MANIFEST.json`, `STARRED_DOMAIN_OVERLAYS.json`, `scripts/scaffold_tier0_repo.py`, `.github/workflows/*.yml` |
| [ADR-0002](ADR-0002-two-ecosystem-isolation-and-proportional-harness-profiles.md) | Two-Ecosystem Isolation & Proportional Harness Profiles (`light \| standard \| advanced`) | Accepted | 2026-11-29 | `STUDIO_ORG_MANIFEST.json`, `docs/WORKSPACE_TOPOLOGY.md`, `scripts/scaffold_tier0_repo.py` |
| [ADR-0003](ADR-0003-exact-toolchain-pins-and-fail-closed-upstream-identity-receipts.md) | Exact Toolchain Pins & Fail-Closed Upstream Identity Receipts | Proposed | 2026-12-04 | `scripts/check_upstream_drift.py`, `mise.toml`, `.github/workflows/weekly-upstream-drift.yml`, `tests/test_upstream_pin_identity.py` |
<!-- END:ADR_CATALOG -->
