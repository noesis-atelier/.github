# Studio Org Tier-0 — Declarative Upstream Task Runner (`just`)
set shell := ["bash", "-euo", "pipefail", "-c"]

default:
    @just --list

lint:
    ruff check .

fmt:
    ruff format scripts tests

fmt-check:
    ruff format --check scripts tests

ast:
    ast-grep scan --config sgconfig.yml

zizmor:
    zizmor --strict-collection --offline .github/workflows/

gitleaks:
    gitleaks dir --redact .

test:
    python3 -m unittest discover -s tests -v

sync-workers:
    python3 scripts/scaffold_tier0_repo.py --sync-workers .

validate:
    python3 scripts/scaffold_tier0_repo.py --validate-manifest

upstream-drift:
    python3 scripts/check_upstream_drift.py --check-parity

check: lint fmt-check ast zizmor gitleaks validate upstream-drift test
