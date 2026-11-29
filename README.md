# studio-org-dot-github

Two-Tier Hybrid (`ADR-0001`) control plane, SPDX-OSI starred domain overlays, reusable SHA-pinned GitHub Actions workflows, and single-command LLM-native Tier-0 project scaffold generator (ready to push to `<new-org>/.github`).

## Structure

- `STUDIO_ORG_MANIFEST.json`: Two-Tier Hybrid org governance contract, pinned CLI toolchain, 6/6 stdio MCP spec, and banned-artifact policy.
- `STARRED_DOMAIN_OVERLAYS.json` & `docs/starred-domain-overlays.md`: Audit of `644` starred GitHub repos filtered by the strict Tier-0 SPDX OSI firewall across 4 project overlays (`illustration-learning`, `touchdesigner-creative-av`, `compounding-research`, `personal-utilities`).
- `.github/workflows/`: Reusable 40-char SHA-pinned workflows (`_tier0-python-gate.yml`, `_tier0-web-creative-gate.yml`, `_tier0-security-gate.yml`, `ci.yml`) with top-level `permissions: {}` and `step-security/harden-runner`.
- `scripts/scaffold_tier0_repo.py` & `templates/tier0-project-scaffold/`: Single-command generator producing full Tier-0 compliant repositories for any of the 4 overlays.
- `docs/adr/CATALOG.md`: Living MADR 4.0 Architecture Decision Record catalog.

## Quick Start

```bash
# Scaffold a new project with a domain overlay
python3 scripts/scaffold_tier0_repo.py --name my-creative-lab --overlay touchdesigner-creative-av --output ../my-creative-lab

# Run all control-plane verification gates
just check
```
