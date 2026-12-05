---
status: proposed
date: 2026-12-04
decision-makers: Studio Org Owner
consulted: Tier-0 Foundation Lead
informed: noesis-atelier Tier-1 and Tier-2 repository owners
---

# ADR-0003: Exact Toolchain Pins & Fail-Closed Upstream Identity Receipts

Extends [ADR-0001](ADR-0001-two-tier-hybrid-org-and-spdx-overlays.md) (SHA-pinned supply chain) and [ADR-0002](ADR-0002-two-ecosystem-isolation-and-proportional-harness-profiles.md) (local gates as the authoritative full toolchain). Neither is superseded.

## Context and Problem Statement

`scripts/check_upstream_drift.py` is the control plane's only upstream-pin gate. Two gaps showed up against real inputs on 2026-12-04:

1. **Success receipts that were not verified.** Hosted weekly run `46577797449` (2026-12-01) concluded `success` while `trivy` and `aquasecurity/trivy-action` were `lookup-failed`. The `--online` mode also never checked that a pinned SHA is the commit of its reviewed tag. It did not reject archived upstreams or tags that were withdrawn or never released. Given the same inputs, the origin script exited `0`: it reported archived `actions/create-release` as `current`, a repointed `actions/checkout` tag as `drift-available`, and a never-released `orca 1.4.999` as `drift-available`.
2. **Floating refs on the local authoritative gate.** `mise.toml` pinned tools by `major.minor` prefix (`ruff = "0.17"`), and the offline parity check *required* that prefix form. mise resolves a prefix to the newest matching install or release, so local `just check` could run a different patch than CI's exact pins (`uvx ruff==0.17.6`, `gitleaks` binary `8.30.1`). Pre-commit revs in the scaffold template and the scaffold generator were not checked at all. The test helper `_resolve_tool` picked gate binaries by reverse-lexical path order (`0.9.0` sorts above `0.17.6`). It also ignored `MISE_DATA_DIR`/`XDG_DATA_HOME`, and its recursive walk of about 94k install directories cost about 2.5 s per call (about 18 s of each `just check`).

How should the control plane prove that every reviewed pin is immutable, canonical and still published, without treating a fallback or partial lookup as success?

## Decision Drivers

* Fail-closed hygiene: an unverified receipt must never read as green.
* Artifact identity: a reviewed tag must dereference to the exact pinned 40-char commit.
* Canonical, maintained upstreams: archived, disabled, moved or forked sources are rejected.
* Local/CI parity under ADR-0002: local gates run the same exact versions CI pins.
* Proportionality: reuse the existing entry points (`just upstream-drift`, `prek`, `weekly-upstream-drift.yml`); no new service, tool or dependency.

## Considered Options

* Fail-closed online identity receipt plus exact `mise.toml` pins (extend `check_upstream_drift.py`).
* Keep advisory-only drift reporting and `major.minor` mise prefixes.
* Adopt `mise.lock` (`[settings] lockfile = true`) for checksum-locked local tools.

## Decision Outcome

Chosen option: "Fail-closed online identity receipt plus exact `mise.toml` pins", because it is the only option that closes both observed gaps using entry points that already exist and the stdlib only.

* `--online` verifies every target (UPSTREAM.md actions, `upstream-map.toml` toolchain, every pre-commit hook repo). Through REST metadata, the upstream must be canonical (`full_name` matches, not a fork) and neither archived nor disabled. Through anonymous `git ls-remote` (peeled `^{}` for annotated tags), the reviewed tag must exist and, for SHA pins, resolve to the pinned commit. Using git for identity matches what Actions and pre-commit actually fetch, and it avoids per-org token policies. On hosted runs `47454289968`/`47454512580`, the job `GITHUB_TOKEN` received `HTTP 403` from the aquasecurity org's git-database REST endpoints. That is the root cause of the hidden `lookup-failed` in run `46577797449`.
* Statuses `lookup-failed`, `archived`, `non-canonical`, `pin-withdrawn` and `identity-mismatch` exit `3` after the receipt is written. An empty receipt also exits `3`. `drift-available` stays advisory (`--fail-on-drift` → `2`). Transport errors retry once; HTTP 404 is definitive. If an org rejects the job token with HTTP 403, the same public REST endpoint is read anonymously instead.
* `--online` never publishes over offline parity errors (exit `1`), including when `--check-parity` is omitted.
* The receipt schema becomes `studio.upstream-drift.v2`, bound to `source_commit` and `generated_at_utc`, with `verified_count`/`integrity_failed_count`.
* `mise.toml` pins exact versions equal to `pinned_toolchain`; prefixes are rejected offline. `python = "3.13"` stays a runtime selector matching CI `setup-python`.
* All pre-commit revs (control plane, scaffold template, scaffold generator) must be 40-char SHAs with a `# frozen:` tag and identical per repo.
* `_resolve_tool` resolves `<MISE_DATA_DIR | $XDG_DATA_HOME/mise | ~/.local/share/mise>/installs/<tool>/<pin>`, else `PATH`.

### Consequences

* Good, because a weekly receipt that is green now proves 24/24 pins are canonical, published, and identity-matched for a named commit.
* Good, because local tools match CI pins exactly, and `just check` drops from ~33 s to ~5 s.
* Bad, because a sustained GitHub API outage now turns the weekly job red; the artifact is still uploaded (`if: !cancelled()`) and `workflow_dispatch` reruns it.
* Neutral, because the scaffold template `mise.toml.tmpl` keeps prefixes for now. Generated repos are governed by their own gates, and the template changes alongside open PR #34; the follow-up is listed below.

### Confirmation

* `python3 -m unittest tests.test_upstream_pin_identity -v`: failing fixtures (lookup failure, archived, moved/fork, withdrawn tag, repointed tag, online-over-parity-errors, floating mise/pre-commit refs, template divergence, lexical/redirected tool resolution) plus a passing control through `check_upstream_drift.main`.
* `just check` and `prek run --all-files` on the control plane.
* Live: `python3 scripts/check_upstream_drift.py --check-parity --online --json-out <tmp>` exits `0` with `verified_count == checked_count`.

## Pros and Cons of the Options

### Fail-closed online identity receipt plus exact `mise.toml` pins

* Good, because it extends the existing gate and workflow; zero new dependencies.
* Good, because it closes the observed hosted false-green and the floating local refs.
* Bad, because it makes more upstream calls per weekly run (one REST metadata call and one `git ls-remote` per target).

### Keep advisory-only drift reporting and `major.minor` prefixes

* Good, because it means no change.
* Bad, because it leaves the reproduced false-greens (archived/withdrawn/repointed pins reported as `current` or drift) and lets local patch versions float.

### Adopt `mise.lock`

* Good, because it adds per-platform checksums for mise-installed binaries.
* Bad, because it is a new lockfile and setting across every workstation, it is redundant for CI (which never reads `mise.toml`), and it does not address the online receipt gap. It can be revisited if mise-installed tools ever feed hosted CI.

## More Information

* Evidence (2026-12-04/05 UTC, `gh api`, primary sources): all 24 targets returned `archived=false`, canonical `full_name` and tag → pinned commit matches (for example `actions/checkout` `v7.0.1` → `3d3c42e5aac5`, `aquasecurity/trivy-action` `v0.36.0` → `ed142fd0673e`, `pre-commit/pre-commit-hooks` `v6.0.0` → `3e8a8703264a`). Drift available (advisory, out of scope): `astral-sh/setup-uv` `v10.4.2`, `jdx/mise-action` `v5.5.0`, `mise` `v2026.12.3`, `orca` `v1.4.290` (`1.4.283` hold recorded in the manifest), `prek` `v0.6.0`, `step-security/harden-runner` `v2.24.0`, `trivy` `v0.77.0`, `uv` `0.13.13`.
* Template: MADR 4.0.0 (`adr/madr` tag `4.0.0`, released 2024-09-17). ADR-0001/ADR-0002 predate this front-matter form; they stay unchanged as accepted history.
* Follow-up (separate PR, after PR #34 settles): exact pins in `templates/tier0-project-scaffold/mise.toml.tmpl`.
