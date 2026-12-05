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
* Honest counts: only evidence that was actually verified is counted, separately per evidence class.
* Attributable receipts: a published report describes exactly one invocation, checkout and run attempt.
* Local/CI parity under ADR-0002: local gates run the same exact versions CI pins.
* Proportionality: reuse the existing entry points (`just upstream-drift`, `prek`, `weekly-upstream-drift.yml`); no new service, tool or dependency.

## Considered Options

* Fail-closed online identity receipt plus exact `mise.toml` pins (extend `check_upstream_drift.py`).
* Keep advisory-only drift reporting and `major.minor` mise prefixes.
* Adopt `mise.lock` (`[settings] lockfile = true`) for checksum-locked local tools.

## Decision Outcome

Chosen option: "Fail-closed online identity receipt plus exact `mise.toml` pins", because it is the only option that closes both observed gaps using entry points that already exist and the stdlib only.

* **Reviewed publisher identity.** Each target's repository comes from a reviewed binding, never from the URL being examined. Actions are bound to their `UPSTREAM.md` component, whose source URL must name that same repository. Seven of the nine SHA-pinned register Actions are consumed by `uses: <owner>/<repo>@<sha>` lines in the workflows or the scaffold CI template, and each consumed line must match the register. `gitleaks/gitleaks-action` and `jdx/mise-action` are register-only: their pins and tags are checked, but no workflow in this tree consumes them. Toolchain components are bound to `REVIEWED_TOOL_SOURCES` in the checker, and both `upstream-map.toml` and an `UPSTREAM.md` register row must agree with it. The register gained the previously missing `uv`, `mise`, `gitleaks`, `zizmor` and `trivy` rows. A mirror URL in either file is an offline parity error. Pre-commit hooks are bound by hook id to a reviewed publisher table (`REVIEWED_HOOK_SOURCES`). In the control plane, the scaffold template and the scaffold generator, every external hook stanza must name a reviewed hook repository, and every hook id in the stanza must be reviewed for that repository. A substituted publisher fails offline even when its SHA and frozen tag match. Pin agreement across the three sources is checked separately, and it does not by itself establish who publishes a hook. Online, REST metadata must carry a matching `full_name` and actual boolean `fork`, `archived` and `disabled` fields. A missing, null or non-boolean field is `unresolved`.
* **Evidence classes, counted separately.** Through anonymous `git ls-remote` (peeled `^{}` for annotated tags), the reviewed tag must exist. *Pinned Git objects* (the 13 rows with a reviewed 40-char SHA: 9 register Actions, 7 of them consumed and 2 register-only, plus 4 hook repositories) are `matched` only when the tag resolves to that SHA. *Version-only pins* (the 11 toolchain rows) have no reviewed object, so their tag is only `observed`. A moved version tag cannot be detected, and these rows are never counted as identity-verified. *PyPI packages* (`ruff`, `ast-grep-cli`, `prek`, `zizmor`, `codebase-memory-mcp`) must have the exact pinned release, and PyPI's PEP 503-normalized project name must equal the expected one (so `Ast_Grep.CLI` is accepted for `ast-grep-cli`, but an unrelated project is not). Every listed file must be a wheel or sdist whose filename is non-empty, has no whitespace, and parses to that project and version. A wheel's optional build tag must start with an ASCII digit, followed by any remainder. This is exactly packaging 26.3's `parse_wheel_filename` rule (`(\d+)(.*)` with `re.ASCII`), so `1.post2` and `2+local` are accepted and `preview`, `_1` and U+0661 are rejected. The tests carry that oracle's verdicts and re-check them against `packaging==26.3` when it is importable; it is not a runtime dependency. This is checked before any file is counted. The release must not be yanked and must have at least one non-yanked file, and every usable file must carry a sha256 digest. Otherwise the result is `pin-withdrawn`, `unavailable` → `lookup-failed`, `unresolved` or `identity-mismatch`. A passing row must record a positive usable-file count and a sha256 over the sorted `digest  filename` list. This establishes what PyPI's JSON API currently lists for the pinned release and the sha256 values it reports. It does not download or re-hash distributions, and it does not tie a file to a source commit. *Package provenance* is claimed only for `prek`, the one pinned release that PyPI serves PEP 740 publisher attestations for. Every usable file must have an Integrity API attestation bundle whose publisher is GitHub `j178/prek`, with a subject whose name and sha256 equal PyPI's. That establishes that PyPI accepted the upload from that Trusted Publisher repository, because PyPI verifies attestations at upload. It does not re-verify the Sigstore signatures locally, pin the publishing workflow, or establish the build's source commit. No trusted digest is held in-repo for the other four packages, so their artifacts are reported as `published`, not provenance-verified. Package drift is judged on PyPI only, and a null or absent latest version is `lookup-failed`, never drift. Using git for tag identity matches what Actions and pre-commit actually fetch, and it avoids per-org token policies. On hosted runs `47454289968`/`47454512580`, the job `GITHUB_TOKEN` received `HTTP 403` from the aquasecurity org's git-database REST endpoints. That is the root cause of the hidden `lookup-failed` in run `46577797449`.
* Statuses `lookup-failed`, `unresolved`, `archived`, `non-canonical`, `pin-withdrawn` and `identity-mismatch` exit `3`, with a complete failure report. An empty receipt also exits `3`. `drift-available` stays advisory (`--fail-on-drift` → `2`). Transport errors retry once; HTTP 404 is definitive. If an org rejects the job token with HTTP 403, the same public REST endpoint is read anonymously instead.
* `--online` never publishes a receipt over offline parity errors (exit `1`), including when `--check-parity` is omitted. The published report is a `parity-failed` diagnostic with no items.
* **One attributable report per invocation (schema `studio.upstream-drift.v3`).** `--json-out` first deletes any existing file at the path. The input inventory covers every required input, and records `null` for an absent one. Every input is read exactly once into an in-memory snapshot. The parity decision, the derived target inventory and the recorded input digests all come from that snapshot, so a decision about one set of bytes can never be published beside another set's digests. Before publication, `HEAD` is resolved once to a commit ID, and that captured ID is used for the tree listing, every blob comparison and `source.commit`. The snapshot bytes must match both the commit's blob (`git ls-tree`, git blob ids) and the sha256 recorded in the report, so a checkout that moves mid-run cannot pair the named commit with another revision's digests. The committed workflow file set must equal the checkout's. A tracked input that is missing, changed, untracked, ignored or not a regular file is unpublishable. A row with verified package evidence must carry a positive file count and a valid file-set digest. The report is bound to the invocation ID and flags, and to the checked-out `HEAD`. Every input file must be tracked, unmodified and not ignored, and `GITHUB_SHA` must equal `HEAD`. The report also binds the checker's own digest (it must be the checked-out script), the sha256 inventory of the inputs parity read (re-hashed before promotion), the hosted run ID and attempt, and the expected target inventory. Validation requires unique rows equal to that inventory, per-row pins, evidence enums consistent with status, recomputed counts, and an `outcome` (`pass`, `parity-only`, `parity-failed`, `drift-gated`, `integrity-failed`) consistent with `exit_code`. The checker then stages the report under an invocation-unique name, fsyncs it and promotes it with `os.replace`. A report that cannot be attributed or validated, or that fails to write, is never published (exit `4`). The weekly job runs the checker in a directory freshly created by `mktemp -d`. Only after promotion does the checker append `report-path`/`report-sha256` to `$GITHUB_OUTPUT` (`--publish-output`). The upload step runs only when that output exists and reads that exact path, so an early or failed invocation exposes nothing. A promoted failure diagnostic is still handed off, while the checker keeps its nonzero exit.
* `mise.toml` pins exact versions equal to `pinned_toolchain`; prefixes are rejected offline. `python = "3.13"` stays a runtime selector matching CI `setup-python`.
* All pre-commit revs (control plane, scaffold template, scaffold generator) must be 40-char SHAs with a `# frozen:` tag and identical per repo.
* `_resolve_tool` resolves `<MISE_DATA_DIR | $XDG_DATA_HOME/mise | ~/.local/share/mise>/installs/<tool>/<pin>`, else `PATH`.

### Consequences

* Good, because a green weekly receipt now states exactly what was proven for a named commit and run attempt. All 24 targets are canonical reviewed upstreams whose pinned tags exist. 13/13 pinned Git objects are identity-matched. The 11 version-only tags are observed but not identity-verified. 5/5 exact PyPI releases are usable with sha256 digests, and 1/1 claimed package provenance (`prek`) is publisher-attested.
* Good, because local tools match CI pins exactly, and `just check` drops from ~33 s to ~5 s.
* Bad, because a sustained GitHub API or PyPI outage now turns the weekly job red. A complete failure report is still uploaded (`if: !cancelled()`) when it can be attributed, and `workflow_dispatch` reruns it.
* Neutral, because version-only toolchain pins (release binaries installed by mise or setup actions) still have no reviewed object or artifact digest. A moved upstream tag is visible only as a changed `resolved_commit`. Closing that gap needs reviewed release-asset digests (or `mise.lock`), which is deferred.
* Neutral, because the scaffold template `mise.toml.tmpl` keeps prefixes for now. Generated repos are governed by their own gates, and the template changes alongside open PR #34; the follow-up is listed below.

### Confirmation

* `python3 -m unittest tests.test_upstream_pin_identity -v` runs disposable committed git fixtures through `check_upstream_drift.main`. Passing controls: an unchanged run with per-class counts, repeated runs with identical evidence, and hosted run/attempt binding. Failing controls: lookup failure, archived, moved/fork, withdrawn tag, repointed tag, incomplete or null repository metadata, mirror URLs in the register or map, a missing register row, PyPI unavailable, withdrawn, empty or yanked releases, a mismatched release version or missing digest, a null registry version, provenance with the wrong publisher, the wrong digest or no attestation, online-over-parity-errors, a stale report surviving parity-failed or parity-only runs, an interrupted write, a wrong `GITHUB_SHA`, a source archive without a commit, dirty inputs, a missing run attempt, a source-revision timeout, and tampered reports. The file also keeps the floating mise/pre-commit ref, template divergence and lexical/redirected tool resolution controls.
* Final-head controls for review 177/e4724 (failing before the fix, passing after). Publication: a missing tracked input, positive package rows without a file count or digest, and the `--publish-output` handoff on the reject, normal and failure-diagnostic paths. The suite also checks the weekly upload wiring and a committed-absent input's attributable parity diagnostic. Hook publishers: a substituted publisher in one source and in every source, and a reviewed hook id under another publisher, against the actual reviewed publishers. The tests also confirm the seven consumed and two register-only Actions. PyPI identity: an unrelated project, a missing project name, missing, empty or whitespace filenames, and distributions for another project, version or extension, against an equivalent normalized project.
* `just check` and `prek run --all-files` on the control plane.
* Live, from a clean checkout: `python3 scripts/check_upstream_drift.py --check-parity --online --json-out <tmp>` exits `0` with outcome `pass` and `git_object_verified_count == git_object_claimed_count`, `package_verified_count == package_claimed_count` and `provenance_verified_count == provenance_claimed_count`.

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

* Live receipt (2026-12-05 UTC, committed disposable copy of this branch): exit `0`, outcome `pass`, 24 checked, 16 current, 8 advisory drift. Git objects 13/13, version-only tags observed 11/11, PyPI releases 5/5, provenance 1/1. Only `prek` 0.5.12 has PyPI attestations (`GitHub j178/prek release.yml`); `ruff`, `ast-grep-cli`, `zizmor` and `codebase-memory-mcp` serve none for their pinned releases.
* Evidence (2026-12-04/05 UTC, `gh api`, primary sources): all 24 targets returned `archived=false`, a canonical `full_name` and an existing pinned tag. For the 13 SHA-pinned rows, that tag resolves to the pinned commit (for example `actions/checkout` `v7.0.1` → `3d3c42e5aac5`, `aquasecurity/trivy-action` `v0.36.0` → `ed142fd0673e`, `pre-commit/pre-commit-hooks` `v6.0.0` → `3e8a8703264a`). Drift available (advisory, out of scope): `astral-sh/setup-uv` `v10.4.2`, `jdx/mise-action` `v5.5.0`, `mise` `v2026.12.3`, `orca` `v1.4.290` (`1.4.283` hold recorded in the manifest), `prek` `v0.6.0`, `step-security/harden-runner` `v2.24.0`, `trivy` `v0.77.0`, `uv` `0.13.13`.
* Template: MADR 4.0.0 (`adr/madr` tag `4.0.0`, released 2024-09-17). ADR-0001/ADR-0002 predate this front-matter form; they stay unchanged as accepted history.
* Follow-up (separate PR, after PR #34 settles): exact pins in `templates/tier0-project-scaffold/mise.toml.tmpl`.
