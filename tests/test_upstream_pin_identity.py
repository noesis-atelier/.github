"""Fail-closed upstream pin identity, evidence-class, publication and floating-ref gates (ADR-0003).

Every online run uses a disposable git fixture (a committed copy of this worktree) and in-memory GitHub,
`git ls-remote` and PyPI doubles, so receipts are bound to a real checkout without touching the network.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from typing import Any
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import check_upstream_drift as drift  # noqa: E402
from test_scaffold_and_overlays import _resolve_tool  # noqa: E402

_REPO = r"([^/]+/[^/]+)"
_IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache", ".pytest_cache", ".venv")
_FIXTURE_DIR: tempfile.TemporaryDirectory[str] | None = None
FIXTURE = ROOT


def _git(repo: pathlib.Path, *args: str) -> str:
    argv = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
    argv += ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    # No detached auto-gc/maintenance: it could still be writing .git/objects while the fixture is removed.
    argv += ["-c", "gc.auto=0", "-c", "maintenance.auto=false", *args]
    return subprocess.run(argv, cwd=repo, check=True, capture_output=True, text=True).stdout


def _copy(tmp: pathlib.Path, mutate: Callable[[pathlib.Path], None] | None = None) -> pathlib.Path:
    repo = tmp / "repo"
    shutil.copytree(ROOT, repo, ignore=_IGNORE)
    if mutate:
        mutate(repo)
    return repo


def _commit(repo: pathlib.Path) -> pathlib.Path:
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "fixture")
    return repo


def _replace(rel: str, old: str, new: str) -> Callable[[pathlib.Path], None]:
    def mutate(repo: pathlib.Path) -> None:
        path = repo / rel
        text = path.read_text(encoding="utf-8")
        assert old in text, (rel, old)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    return mutate


def setUpModule() -> None:
    global _FIXTURE_DIR, FIXTURE
    _FIXTURE_DIR = tempfile.TemporaryDirectory()
    FIXTURE = _commit(_copy(pathlib.Path(_FIXTURE_DIR.name)))


def tearDownModule() -> None:
    if _FIXTURE_DIR is not None:
        _FIXTURE_DIR.cleanup()


def _env(**extra: str) -> dict[str, str]:
    """The ambient environment without hosted-run variables (CI runs these tests inside Actions)."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}, **extra}


def _pypi_file(name: str, yanked: bool = False) -> dict[str, Any]:
    return {
        "filename": name,
        "yanked": yanked,
        "digests": {"sha256": hashlib.sha256(name.encode()).hexdigest()},
    }


def _provenance(repo: str, name: str, digest: str) -> dict[str, Any]:
    statement = {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": name, "digest": {"sha256": digest}}],
    }
    envelope = {"statement": base64.b64encode(json.dumps(statement).encode()).decode(), "signature": "c2ln"}
    publisher = {"kind": "GitHub", "repository": repo, "workflow": "release.yml"}
    return {
        "version": 1,
        "attestation_bundles": [{"publisher": publisher, "attestations": [{"envelope": envelope}]}],
    }


class FakeUpstream:
    """In-memory GitHub, git and PyPI doubles built from the control plane's own reviewed pins."""

    def __init__(self, targets: dict[str, dict[str, Any]]) -> None:
        self.meta: dict[str, dict[str, Any]] = {}
        self.refs: dict[tuple[str, str], str] = {}
        self.latest: dict[str, str] = {}
        self.unreachable: set[str] = set()
        self.pypi: dict[tuple[str, str], dict[str, Any]] = {}
        self.pypi_latest: dict[str, Any] = {}
        self.provenance: dict[tuple[str, str, str], dict[str, Any]] = {}
        for idx, entry in enumerate(sorted(targets.values(), key=lambda e: (e["repo"], e["pinned"]))):
            repo = entry["repo"]
            self.meta[repo] = {"full_name": repo, "archived": False, "disabled": False, "fork": False}
            self.latest.setdefault(repo, entry["pinned"])
            self.refs[(repo, entry["pinned"])] = entry.get("expected_sha") or f"{idx:040x}"
            if pkg := entry.get("pypi_package"):
                ver = entry["pinned"].lstrip("v")
                dist = pkg.replace("-", "_")
                files = [_pypi_file(f"{dist}-{ver}-py3-none-any.whl"), _pypi_file(f"{dist}-{ver}.tar.gz")]
                self.pypi[(pkg, ver)] = {
                    "info": {"name": pkg, "version": ver, "yanked": False},
                    "urls": files,
                }
                self.pypi_latest[pkg] = ver
                if entry.get("provenance_claimed"):
                    for f in files:
                        self.provenance[(pkg, ver, f["filename"])] = _provenance(
                            repo, f["filename"], f["digests"]["sha256"]
                        )

    def ls_remote(self, repo: str, tags: list[str]) -> dict[str, str]:
        if f"git:{repo}" in self.unreachable:
            raise drift.UpstreamLookupError(f"simulated git transport failure: {repo}")
        return {tag: self.refs[(repo, tag)] for tag in tags if (repo, tag) in self.refs}

    def __call__(self, path: str) -> Any:
        if path in self.unreachable:
            raise drift.UpstreamLookupError(f"simulated transport failure: {path}")
        routes = (
            (rf"repos/{_REPO}", lambda m: self.meta.get(m.group(1))),
            (rf"repos/{_REPO}/releases/latest", self._latest),
            (rf"repos/{_REPO}/releases\?per_page=1", lambda m: [x] if (x := self._latest(m)) else None),
        )
        for pattern, handler in routes:
            if (m := re.fullmatch(pattern, path)) and (found := handler(m)) is not None:
                return found
        raise drift.UpstreamNotFound(path)

    def pypi_get(self, path: str) -> Any:
        if "pypi" in self.unreachable or path in self.unreachable:
            raise drift.UpstreamLookupError(f"simulated PyPI transport failure: {path}")
        if (m := re.fullmatch(r"pypi/([^/]+)/json", path)) and m.group(1) in self.pypi_latest:
            return {"info": {"version": self.pypi_latest[m.group(1)]}}
        if (m := re.fullmatch(r"pypi/([^/]+)/([^/]+)/json", path)) and m.groups() in self.pypi:
            return self.pypi[m.groups()]
        if (m := re.fullmatch(r"integrity/([^/]+)/([^/]+)/([^/]+)/provenance", path)) and m.groups() in (
            self.provenance
        ):
            return self.provenance[m.groups()]
        raise drift.UpstreamNotFound(path)

    def _latest(self, m: re.Match[str]) -> dict[str, str] | None:
        tag = self.latest.get(m.group(1))
        return {"tag_name": tag, "published_at": "2026-11-29T00:00:00Z"} if tag else None


def _targets(repo_root: pathlib.Path | None = None) -> dict[str, dict[str, Any]]:
    errors, targets = drift.check_parity(repo_root or FIXTURE)
    assert errors == [], errors
    return targets


def _main(
    fake: FakeUpstream | None,
    repo_root: pathlib.Path | None = None,
    argv: tuple[str, ...] = ("--check-parity", "--online"),
    env: dict[str, str] | None = None,
    json_out: pathlib.Path | None = None,
    extra: tuple[str, ...] = (),
) -> tuple[int, dict[str, Any] | None, str]:
    """Run `check_upstream_drift.main` exactly as the weekly job does, returning (rc, report, stderr)."""
    fake = fake or FakeUpstream(_targets())
    with tempfile.TemporaryDirectory() as tmp:
        report_path = json_out or pathlib.Path(tmp) / "report.json"
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(os.environ, env if env is not None else _env(), clear=True),
            mock.patch.object(drift, "_api_get", fake),
            mock.patch.object(drift, "_ls_remote_tags", fake.ls_remote),
            mock.patch.object(drift, "_pypi_get", fake.pypi_get),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            rc = drift.main(
                ["--repo-root", str(repo_root or FIXTURE), *argv, "--json-out", str(report_path), *extra]
            )
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else None
    return rc, report, err.getvalue()


def _item(report: dict[str, Any], name: str) -> dict[str, Any]:
    return next(i for i in report["items"] if i["name"] == name)


class TestOnlinePinIdentityReceipt(unittest.TestCase):
    """Rule 3/4: the online receipt is fresh, nonempty, bound to a commit, and identity-verified."""

    def test_passing_control_counts_each_evidence_class_separately(self) -> None:
        targets = _targets()
        rc, report, err = _main(FakeUpstream(targets))
        self.assertEqual(rc, 0, err)
        self.assertEqual(report["outcome"], "pass")
        self.assertEqual(report["source"]["commit"], _git(FIXTURE, "rev-parse", "HEAD").strip())
        self.assertEqual(report["run"], {"kind": "local"})
        self.assertNotIn("verified_count", report)
        expected_counts = {
            "checked_count": 24,
            "current_count": 24,
            "integrity_failed_count": 0,
            "git_object_claimed_count": 13,
            "git_object_verified_count": 13,
            "version_only_count": 11,
            "version_tag_observed_count": 11,
            "package_claimed_count": 5,
            "package_verified_count": 5,
            "provenance_claimed_count": 1,
            "provenance_verified_count": 1,
        }
        self.assertEqual({k: report[k] for k in expected_counts}, expected_counts)
        self.assertEqual(len(targets), report["checked_count"])
        hooks = _item(report, "pre-commit:pre-commit/pre-commit-hooks")
        self.assertEqual(hooks["resolved_commit"], "3e8a8703264a2f4a69428a0aa4dcb512790b2c8c")
        self.assertEqual(hooks["evidence"]["git_object"], "matched")
        trivy_action = _item(report, "aquasecurity/trivy-action")
        self.assertEqual(trivy_action["resolved_commit"], "ed142fd0673e97e23eac54620cfb913e5ce36c25")
        ruff = _item(report, "ruff")
        self.assertEqual(
            ruff["evidence"], {"git_object": "not-claimed", "version_tag": "observed", "package": "published"}
        )
        self.assertIn("no reviewed SHA", ruff["identity_detail"])
        self.assertEqual(_item(report, "prek")["evidence"]["package"], "provenance-verified")
        self.assertEqual(_item(report, "trivy")["evidence"]["package"], "not-claimed")

    def test_lookup_failure_is_a_failure_receipt_attributed_to_the_run(self) -> None:
        # Reproduces hosted weekly run 46577797449: trivy lookups failed yet the job succeeded.
        fake = FakeUpstream(_targets())
        fake.unreachable.add("repos/aquasecurity/trivy")
        rc, report, err = _main(fake)
        self.assertEqual(rc, 3)
        self.assertEqual((report["outcome"], report["exit_code"]), ("integrity-failed", 3))
        self.assertEqual(report["source"]["commit"], _git(FIXTURE, "rev-parse", "HEAD").strip())
        self.assertEqual(_item(report, "trivy")["status"], "lookup-failed")
        self.assertEqual(report["integrity_failed_count"], 1)
        self.assertIn("[FAIL] trivy: lookup-failed", err)

    def test_transport_errors_retry_once_but_404_is_definitive(self) -> None:
        calls: list[str] = []

        def flaky(path: str) -> Any:
            calls.append(path)
            if path == "repos/a/flaky" and calls.count(path) == 1:
                raise drift.UpstreamLookupError("transient")
            if path == "repos/a/gone":
                raise drift.UpstreamNotFound(path)
            if path == "repos/a/down":
                raise drift.UpstreamLookupError("persistent")
            return {"ok": path}

        with mock.patch.object(drift, "_api_get_once", flaky):
            self.assertEqual(drift._api_get("repos/a/flaky"), {"ok": "repos/a/flaky"})
            with self.assertRaises(drift.UpstreamNotFound):
                drift._api_get("repos/a/gone")
            with self.assertRaises(drift.UpstreamLookupError):
                drift._api_get("repos/a/down")
        self.assertEqual(calls.count("repos/a/flaky"), 2)
        self.assertEqual(calls.count("repos/a/gone"), 1)
        self.assertEqual(calls.count("repos/a/down"), 2)

    def test_git_identity_transport_failure_is_lookup_failed(self) -> None:
        # Hosted run 47454512580: the job token got HTTP 403 on aquasecurity git-database endpoints.
        fake = FakeUpstream(_targets())
        fake.unreachable.add("git:aquasecurity/trivy-action")
        rc, report, err = _main(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "aquasecurity/trivy-action")["status"], "lookup-failed")
        self.assertIn("[FAIL] aquasecurity/trivy-action: lookup-failed", err)

    def test_ls_remote_prefers_peeled_commit_and_omits_absent_tags(self) -> None:
        stdout = (
            "a9c7b0f06e461e9d4b4d1711f154ee024b8d7ab8\trefs/tags/v0.36.0\n"
            "ed142fd0673e97e23eac54620cfb913e5ce36c25\trefs/tags/v0.36.0^{}\n"
        )
        done = subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr="")
        with mock.patch.object(drift.subprocess, "run", return_value=done) as run:
            resolved = drift._ls_remote_tags("aquasecurity/trivy-action", ["v0.36.0", "v9.9.9"])
        self.assertEqual(resolved, {"v0.36.0": "ed142fd0673e97e23eac54620cfb913e5ce36c25"})
        argv = run.call_args.args[0]
        self.assertEqual(
            argv[1:4], ["ls-remote", "--tags", "https://github.com/aquasecurity/trivy-action.git"]
        )
        self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")

    def test_token_rejected_403_reads_public_endpoint_anonymously(self) -> None:
        denied = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="gh: Forbidden (HTTP 403)"
        )
        with (
            mock.patch.object(drift.shutil, "which", return_value="gh"),
            mock.patch.object(drift.subprocess, "run", return_value=denied),
            mock.patch.object(drift, "_https_get_json", return_value={"tag_name": "v0.36.0"}) as https_get,
            mock.patch.dict(os.environ, {"GH_TOKEN": "job-token-value"}),
        ):
            self.assertEqual(drift._api_get_once("repos/a/b/releases/latest"), {"tag_name": "v0.36.0"})
        https_get.assert_called_once_with("https://api.github.com/repos/a/b/releases/latest", headers={})

    def test_archived_upstream_rejected(self) -> None:
        fake = FakeUpstream(_targets())
        fake.meta["jdx/mise-action"]["archived"] = True
        rc, report, _ = _main(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "jdx/mise-action")["status"], "archived")

    def test_moved_or_forked_upstream_rejected_as_non_canonical(self) -> None:
        fake = FakeUpstream(_targets())
        fake.meta["xerj-org/xerj"]["full_name"] = "someone-else/xerj"
        fake.meta["j178/prek"]["fork"] = True
        rc, report, _ = _main(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "xerj")["status"], "non-canonical")
        self.assertEqual(_item(report, "prek")["status"], "non-canonical")

    def test_withdrawn_tag_rejected(self) -> None:
        fake = FakeUpstream(_targets())
        for key in [k for k in fake.refs if k[0] == "gitleaks/gitleaks"]:
            del fake.refs[key]  # upstream withdrew the release tag (both `8.30.1` and `v8.30.1` spellings)
        rc, report, _ = _main(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "gitleaks")["status"], "pin-withdrawn")
        self.assertEqual(_item(report, "gitleaks")["evidence"]["version_tag"], "absent")
        self.assertEqual(_item(report, "pre-commit:gitleaks/gitleaks")["status"], "pin-withdrawn")

    def test_repointed_tag_rejected_as_identity_mismatch(self) -> None:
        fake = FakeUpstream(_targets())
        for repo, tag in (("actions/checkout", "v7.0.1"), ("astral-sh/ruff-pre-commit", "v0.17.6")):
            self.assertIn((repo, tag), fake.refs)
            fake.refs[(repo, tag)] = "f" * 40
        rc, report, err = _main(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "actions/checkout")["status"], "identity-mismatch")
        self.assertEqual(_item(report, "actions/checkout")["evidence"]["git_object"], "mismatched")
        self.assertEqual(_item(report, "pre-commit:astral-sh/ruff-pre-commit")["status"], "identity-mismatch")
        self.assertEqual(report["git_object_verified_count"], 11)
        self.assertIn("identity-mismatch", err)

    def test_online_mode_never_publishes_a_receipt_over_parity_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp), _replace("mise.toml", '"1.33.1"', '"1.32.0"')))
            rc, report, err = _main(FakeUpstream(_targets()), repo_root=repo, argv=("--online",))
        self.assertEqual(rc, 1)
        self.assertEqual((report["outcome"], report["exit_code"], report["items"]), ("parity-failed", 1, []))
        self.assertTrue(
            any("mise.toml zizmor=" in e for e in report["parity_errors"]), report["parity_errors"]
        )
        self.assertIn("mise.toml zizmor=", err)


class TestCanonicalPublisherIdentity(unittest.TestCase):
    """Finding 2: identity comes from the reviewed publisher, not from the URL under examination."""

    def _parity(self, mutate: Callable[[pathlib.Path], None]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            errors, _ = drift.check_parity(_copy(pathlib.Path(tmp), mutate))
        return errors

    def test_genuine_canonical_sources_bind_to_reviewed_publishers(self) -> None:
        errors, targets = drift.check_parity(ROOT)
        self.assertEqual(errors, [])
        self.assertEqual(targets["ruff"]["repo"], "astral-sh/ruff")
        self.assertEqual(targets["actions/checkout"]["repo"], "actions/checkout")
        self.assertEqual(
            {k: t["repo"] for k, t in targets.items() if t["category"] == "toolchain"},
            drift.REVIEWED_TOOL_SOURCES,
        )

    def test_benign_mirror_register_url_for_consumed_action_rejected(self) -> None:
        errors = self._parity(
            _replace(
                "UPSTREAM.md",
                "https://github.com/actions/checkout |",
                "https://github.com/benign-mirror/checkout |",
            )
        )
        self.assertTrue(
            any("actions/checkout" in e and "does not name the consumed" in e for e in errors), errors
        )

    def test_benign_mirror_map_url_for_tool_rejected(self) -> None:
        errors = self._parity(
            _replace(
                "upstream-map.toml",
                "https://github.com/astral-sh/ruff",
                "https://github.com/benign-mirror/ruff",
            )
        )
        self.assertTrue(any("upstream-map.toml ruff repo" in e for e in errors), errors)

    def test_benign_mirror_register_url_for_tool_rejected(self) -> None:
        errors = self._parity(
            _replace(
                "UPSTREAM.md",
                "https://github.com/astral-sh/ruff |",
                "https://github.com/benign-mirror/ruff |",
            )
        )
        self.assertTrue(any("UPSTREAM.md astral-sh/ruff source URL" in e for e in errors), errors)

    def test_tool_without_register_row_is_unresolved(self) -> None:
        def drop_trivy_row(repo: pathlib.Path) -> None:
            path = repo / "UPSTREAM.md"
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            path.write_text("".join(ln for ln in lines if not ln.startswith("| `aquasecurity/trivy` |")))

        errors = self._parity(drop_trivy_row)
        self.assertTrue(any("missing reviewed component 'aquasecurity/trivy'" in e for e in errors), errors)

    def test_incomplete_repository_metadata_is_unresolved(self) -> None:
        cases = {
            "full_name only": {"full_name": "actions/checkout"},
            "null flags": {"full_name": "actions/checkout", "fork": None, "archived": None, "disabled": None},
            "missing full_name": {"fork": False, "archived": False, "disabled": False},
            "string flag": {
                "full_name": "actions/checkout",
                "fork": "false",
                "archived": False,
                "disabled": False,
            },
        }
        for label, meta in cases.items():
            with self.subTest(label):
                fake = FakeUpstream(_targets())
                fake.meta["actions/checkout"] = meta
                rc, report, _ = _main(fake)
                self.assertEqual(rc, 3)
                item = _item(report, "actions/checkout")
                self.assertEqual(item["status"], "unresolved")
                self.assertEqual(item["evidence"]["git_object"], "unresolved")
                self.assertEqual(report["git_object_verified_count"], 12)


class TestEvidenceClasses(unittest.TestCase):
    """Finding 3: Git objects, observed version tags and package artifacts are verified and counted apart."""

    def test_moved_version_only_tag_is_observed_never_verified(self) -> None:
        fake = FakeUpstream(_targets())
        fake.refs[("astral-sh/ruff", "0.17.6")] = "f" * 40
        rc, report, err = _main(fake)
        self.assertEqual(rc, 0, err)
        ruff = _item(report, "ruff")
        self.assertEqual(ruff["evidence"]["git_object"], "not-claimed")
        self.assertEqual(ruff["evidence"]["version_tag"], "observed")
        self.assertEqual(ruff["resolved_commit"], "f" * 40)
        self.assertEqual(report["git_object_verified_count"], report["git_object_claimed_count"])
        self.assertEqual(report["git_object_claimed_count"], 13)

    def test_unavailable_pypi_fails_closed(self) -> None:
        fake = FakeUpstream(_targets())
        fake.unreachable.add("pypi")
        rc, report, _ = _main(fake)
        self.assertEqual(rc, 3)
        packaged = [i for i in report["items"] if i["pypi_package"]]
        self.assertEqual(len(packaged), 5)
        self.assertTrue(all(i["status"] == "lookup-failed" for i in packaged))
        self.assertTrue(all(i["evidence"]["package"] == "unavailable" for i in packaged))
        self.assertEqual((report["package_verified_count"], report["integrity_failed_count"]), (0, 5))

    def test_withdrawn_empty_or_yanked_release_rejected(self) -> None:
        def no_release(f: FakeUpstream) -> None:
            del f.pypi[("ruff", "0.17.6")]

        def empty(f: FakeUpstream) -> None:
            f.pypi[("ruff", "0.17.6")]["urls"] = []

        def all_files_yanked(f: FakeUpstream) -> None:
            for entry in f.pypi[("ruff", "0.17.6")]["urls"]:
                entry["yanked"] = True

        def release_yanked(f: FakeUpstream) -> None:
            f.pypi[("ruff", "0.17.6")]["info"]["yanked"] = True

        for mutate, detail in (
            (no_release, "not published"),
            (empty, "empty file set"),
            (all_files_yanked, "every file is yanked"),
            (release_yanked, "release is yanked"),
        ):
            with self.subTest(detail):
                fake = FakeUpstream(_targets())
                mutate(fake)
                rc, report, _ = _main(fake)
                self.assertEqual(rc, 3)
                ruff = _item(report, "ruff")
                self.assertEqual(
                    (ruff["status"], ruff["evidence"]["package"]), ("pin-withdrawn", "withdrawn")
                )
                self.assertIn(detail, ruff["package_detail"])
                self.assertEqual(report["package_verified_count"], 4)

    def test_mismatched_or_incomplete_release_evidence_rejected(self) -> None:
        def other_version(f: FakeUpstream) -> None:
            f.pypi[("zizmor", "1.33.1")]["info"]["version"] = "1.33.2"

        def no_digest(f: FakeUpstream) -> None:
            f.pypi[("zizmor", "1.33.1")]["urls"][0]["digests"] = {}

        for mutate, status in ((other_version, "identity-mismatch"), (no_digest, "unresolved")):
            with self.subTest(status):
                fake = FakeUpstream(_targets())
                mutate(fake)
                rc, report, _ = _main(fake)
                self.assertEqual(rc, 3)
                self.assertEqual(_item(report, "zizmor")["status"], status)

    def test_null_registry_version_is_not_drift(self) -> None:
        fake = FakeUpstream(_targets())
        fake.pypi_latest["zizmor"] = None
        rc, report, _ = _main(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "zizmor")["status"], "lookup-failed")
        self.assertEqual(report["drift_count"], 0)

    def test_registry_drift_stays_advisory(self) -> None:
        fake = FakeUpstream(_targets())
        fake.pypi_latest["zizmor"] = "1.34.0"
        rc, report, _ = _main(fake)
        self.assertEqual(rc, 0)
        self.assertEqual(_item(report, "zizmor")["status"], "drift-available")
        rc, report, _ = _main(fake, argv=("--check-parity", "--online", "--fail-on-drift"))
        self.assertEqual((rc, report["outcome"]), (2, "drift-gated"))

    def test_claimed_provenance_must_bind_reviewed_publisher_and_digest(self) -> None:
        wheel = ("prek", "0.5.12", "prek-0.5.12-py3-none-any.whl")

        def other_publisher(f: FakeUpstream) -> None:
            f.provenance[wheel]["attestation_bundles"][0]["publisher"]["repository"] = "benign-mirror/prek"

        def other_digest(f: FakeUpstream) -> None:
            f.provenance[wheel] = _provenance("j178/prek", wheel[2], "0" * 64)

        def absent(f: FakeUpstream) -> None:
            del f.provenance[wheel]

        for mutate, status, package in (
            (other_publisher, "identity-mismatch", "mismatched"),
            (other_digest, "identity-mismatch", "mismatched"),
            (absent, "unresolved", "unresolved"),
        ):
            with self.subTest(mutate.__name__):
                fake = FakeUpstream(_targets())
                mutate(fake)
                rc, report, _ = _main(fake)
                self.assertEqual(rc, 3)
                prek = _item(report, "prek")
                self.assertEqual((prek["status"], prek["evidence"]["package"]), (status, package))
                self.assertEqual(report["provenance_verified_count"], 0)


class TestReportPublication(unittest.TestCase):
    """Finding 1: one complete, validated, attributable report per invocation, promoted atomically."""

    def test_unchanged_valid_runs_publish_distinct_invocations_of_identical_evidence(self) -> None:
        rc1, first, _ = _main(None)
        rc2, second, _ = _main(None)
        self.assertEqual((rc1, rc2), (0, 0))
        self.assertNotEqual(first["invocation"]["id"], second["invocation"]["id"])
        for key in ("source", "inputs", "checker_sha256", "expected_targets", "items"):
            self.assertEqual(first[key], second[key], key)
        paths = [i["path"] for i in first["inputs"]]
        self.assertIn("UPSTREAM.md", paths)
        self.assertIn(drift.CHECKER_REL, paths)

    def _seeded(self, tmp: pathlib.Path) -> tuple[pathlib.Path, dict[str, Any]]:
        out = tmp / "upstream-drift-report.json"
        rc, seeded, _ = _main(None, json_out=out)
        self.assertEqual(rc, 0)
        self.assertTrue(out.is_file())
        return out, seeded

    def test_stale_report_never_survives_a_parity_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out, seeded = self._seeded(pathlib.Path(tmp))
            repo = _commit(_copy(pathlib.Path(tmp) / "broken", _replace("mise.toml", '"1.33.1"', '"1.32.0"')))
            rc, report, _ = _main(None, repo_root=repo, json_out=out)
        self.assertEqual(rc, 1)
        self.assertEqual(report["outcome"], "parity-failed")
        self.assertNotEqual(report["invocation"]["id"], seeded["invocation"]["id"])

    def test_stale_report_never_survives_a_parity_only_invocation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out, seeded = self._seeded(pathlib.Path(tmp))
            rc, report, _ = _main(None, argv=("--check-parity",), json_out=out)
        self.assertEqual(rc, 0)
        self.assertEqual(
            (report["outcome"], report["items"], report["checked_count"]), ("parity-only", [], 0)
        )
        self.assertNotEqual(report["invocation"]["id"], seeded["invocation"]["id"])

    def test_interrupted_write_leaves_no_report_and_no_partial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out, _ = self._seeded(pathlib.Path(tmp))
            with mock.patch.object(drift.os, "fsync", side_effect=OSError("disk full")):
                rc, report, err = _main(None, json_out=out)
            leftovers = sorted(p.name for p in pathlib.Path(tmp).iterdir())
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE)
        self.assertIsNone(report)
        self.assertEqual(leftovers, [])
        self.assertIn("report not published", err)

    def test_wrong_github_sha_is_unpublishable(self) -> None:
        rc, report, err = _main(None, env=_env(GITHUB_SHA="ab" * 20))
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE)
        self.assertIsNone(report)
        self.assertIn("GITHUB_SHA", err)

    def test_source_archive_without_commit_is_unpublishable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = _copy(pathlib.Path(tmp))
            rc, report, err = _main(None, repo_root=archive)
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE)
        self.assertIsNone(report)
        self.assertIn("report not published", err)

    def test_inputs_differing_from_checkout_are_unpublishable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp)))
            with (repo / "UPSTREAM.md").open("a", encoding="utf-8") as fh:
                fh.write("\n")
            rc, report, err = _main(None, repo_root=repo)
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE)
        self.assertIsNone(report)
        self.assertIn("differ from checked-out commit", err)

    def test_hosted_report_is_bound_to_run_and_attempt(self) -> None:
        head = _git(FIXTURE, "rev-parse", "HEAD").strip()
        hosted = {"GITHUB_ACTIONS": "true", "GITHUB_SHA": head, "GITHUB_REPOSITORY": "noesis-atelier/.github"}
        rc, report, err = _main(None, env=_env(**hosted, GITHUB_RUN_ID="47455219672", GITHUB_RUN_ATTEMPT="2"))
        self.assertEqual(rc, 0, err)
        self.assertEqual((report["run"]["run_id"], report["run"]["run_attempt"]), (47455219672, 2))
        rc, report, err = _main(None, env=_env(**hosted, GITHUB_RUN_ID="47455219672"))
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE)
        self.assertIsNone(report)

    def test_source_revision_timeout_is_a_bounded_diagnostic(self) -> None:
        with (
            mock.patch.object(drift.subprocess, "run", side_effect=subprocess.TimeoutExpired(["git"], 20)),
            self.assertRaisesRegex(drift.UnpublishableReport, "TimeoutExpired"),
        ):
            drift._source_binding(FIXTURE, ["UPSTREAM.md"])

    def test_validation_rejects_partial_duplicate_or_misattributed_reports(self) -> None:
        rc, report, _ = _main(None)
        self.assertEqual(rc, 0)
        targets = _targets()

        def tamper(fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
            bad = copy.deepcopy(report)
            fn(bad)
            return bad

        def set_first(field: str, value: Any) -> Callable[[dict[str, Any]], None]:
            return lambda r: r["items"][0].__setitem__(field, value)

        def withdraw_ruff_package(r: dict[str, Any]) -> None:
            next(i for i in r["items"] if i["name"] == "ruff")["evidence"]["package"] = "withdrawn"

        cases = {
            "duplicate row": lambda r: r["items"].append(r["items"][0]),
            "missing row": lambda r: r["items"].pop(),
            "wrong pin": set_first("pinned", "0.0.0"),
            "inflated count": lambda r: r.__setitem__("git_object_verified_count", 14),
            "wrong commit": lambda r: r["source"].__setitem__("commit", "ab" * 20),
            "wrong run": lambda r: r.__setitem__("run", {"kind": "github-actions"}),
            "unverified current row": withdraw_ruff_package,
            "wrong outcome": lambda r: r.__setitem__("exit_code", 3),
        }
        with mock.patch.dict(os.environ, _env(), clear=True):
            source = drift._source_binding(FIXTURE, [i["path"] for i in report["inputs"]])
            drift.validate_report(report, FIXTURE, report["invocation"], targets, source)
            for label, fn in cases.items():
                with self.subTest(label), self.assertRaises(drift.UnpublishableReport):
                    drift.validate_report(tamper(fn), FIXTURE, report["invocation"], targets, source)
            with self.assertRaises(drift.UnpublishableReport):
                drift.validate_report(
                    report, FIXTURE, {**report["invocation"], "id": "other"}, targets, source
                )


class TestFinalHeadPublicationBinding(unittest.TestCase):
    """Review 177/e4724 P1-1: committed inputs, positive evidence and the upload handoff bind to the run."""

    def test_missing_tracked_input_is_unpublishable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp)))
            (
                repo / "mise.toml"
            ).unlink()  # still tracked in HEAD; the checked-out bytes no longer represent it
            rc, report, err = _main(None, repo_root=repo)
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE, err)
        self.assertIsNone(report)
        self.assertIn("mise.toml", err)

    def test_committed_absent_input_publishes_attributable_parity_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp), lambda r: (r / "mise.toml").unlink()))
            rc, report, err = _main(None, repo_root=repo)
        self.assertEqual(rc, 1, err)
        self.assertEqual((report["outcome"], report["exit_code"]), ("parity-failed", 1))
        self.assertIn({"path": "mise.toml", "sha256": None}, report["inputs"])
        self.assertTrue(report["source"]["inputs_match_commit"])

    def test_positive_package_rows_require_file_count_and_digest(self) -> None:
        rc, report, _ = _main(None)
        self.assertEqual(rc, 0)
        targets = _targets()
        cases = {
            "no count": ("package_files", None),
            "zero count": ("package_files", 0),
            "bool count": ("package_files", True),
            "no digest": ("package_digest", None),
            "bad digest": ("package_digest", "not-a-digest"),
        }
        with mock.patch.dict(os.environ, _env(), clear=True):
            source = drift._source_binding(FIXTURE, [i["path"] for i in report["inputs"]])
            drift.validate_report(report, FIXTURE, report["invocation"], targets, source)
            for label, (field, value) in cases.items():
                bad = copy.deepcopy(report)
                next(i for i in bad["items"] if i["name"] == "ruff")[field] = value
                with self.subTest(label), self.assertRaises(drift.UnpublishableReport):
                    drift.validate_report(bad, FIXTURE, report["invocation"], targets, source)

    def test_upload_handoff_names_only_this_invocations_promoted_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outputs = pathlib.Path(tmp) / "github_output"
            outputs.write_text("", encoding="utf-8")
            out = pathlib.Path(tmp) / "report.json"
            rc, report, err = _main(None, json_out=out, extra=("--publish-output", str(outputs)))
            self.assertEqual(rc, 0, err)
            published = dict(line.split("=", 1) for line in outputs.read_text(encoding="utf-8").splitlines())
            self.assertEqual(published["report-path"], str(out.resolve()))
            self.assertEqual(published["report-sha256"], hashlib.sha256(out.read_bytes()).hexdigest())
            outputs.write_text("", encoding="utf-8")
            rc, report, _ = _main(
                None, json_out=out, env=_env(GITHUB_SHA="ab" * 20), extra=("--publish-output", str(outputs))
            )
            self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE)
            self.assertIsNone(report)
            self.assertEqual(outputs.read_text(encoding="utf-8"), "")

    def test_failure_diagnostic_is_handed_off_with_nonzero_exit(self) -> None:
        fake = FakeUpstream(_targets())
        fake.unreachable.add("repos/aquasecurity/trivy")
        with tempfile.TemporaryDirectory() as tmp:
            outputs = pathlib.Path(tmp) / "github_output"
            outputs.write_text("", encoding="utf-8")
            out = pathlib.Path(tmp) / "report.json"
            rc, report, _ = _main(fake, json_out=out, extra=("--publish-output", str(outputs)))
            self.assertEqual((rc, report["outcome"]), (3, "integrity-failed"))
            self.assertIn(f"report-path={out.resolve()}", outputs.read_text(encoding="utf-8"))

    def test_weekly_upload_reads_only_the_checker_handoff(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "weekly-upstream-drift.yml").read_text(encoding="utf-8")
        self.assertIn('mktemp -d "${RUNNER_TEMP}/upstream-drift-', wf)
        self.assertIn('--publish-output "${GITHUB_OUTPUT}"', wf)
        self.assertIn("if: ${{ !cancelled() && steps.drift.outputs.report-path != '' }}", wf)
        self.assertIn("path: ${{ steps.drift.outputs.report-path }}", wf)
        self.assertNotIn("upstream-drift-report.json\n          retention", wf)


class TestFinalHeadHookPublishers(unittest.TestCase):
    """Review 177/e4724 P1-2: each consumed hook is bound to its reviewed publisher in every source."""

    def _parity(self, *mutations: Callable[[pathlib.Path], None]) -> tuple[list[str], dict[str, Any]]:
        def mutate(repo: pathlib.Path) -> None:
            for m in mutations:
                m(repo)

        with tempfile.TemporaryDirectory() as tmp:
            return drift.check_parity(_copy(pathlib.Path(tmp), mutate))

    def test_actual_reviewed_hook_publishers_pass(self) -> None:
        errors, targets = drift.check_parity(ROOT)
        self.assertEqual(errors, [])
        hooks = {k: t["repo"] for k, t in targets.items() if t["category"] == "pre-commit-hook"}
        self.assertEqual(
            hooks,
            {
                "pre-commit:astral-sh/ruff-pre-commit": "astral-sh/ruff-pre-commit",
                "pre-commit:gitleaks/gitleaks": "gitleaks/gitleaks",
                "pre-commit:pre-commit/pre-commit-hooks": "pre-commit/pre-commit-hooks",
                "pre-commit:zizmorcore/zizmor-pre-commit": "zizmorcore/zizmor-pre-commit",
            },
        )

    def test_substituted_publisher_in_one_source_rejected(self) -> None:
        tmpl = "templates/tier0-project-scaffold/.pre-commit-config.yaml.tmpl"
        errors, targets = self._parity(
            _replace(
                tmpl,
                "https://github.com/astral-sh/ruff-pre-commit",
                "https://github.com/benign-mirror/ruff-pre-commit",
            )
        )
        self.assertTrue(any("benign-mirror/ruff-pre-commit" in e and tmpl in e for e in errors), errors)

    def test_substituted_publisher_in_every_source_rejected(self) -> None:
        old, new = "https://github.com/gitleaks/gitleaks\n", "https://github.com/benign-mirror/gitleaks\n"
        errors, _ = self._parity(*(_replace(rel, old, new) for rel in drift.PRECOMMIT_PIN_SOURCES))
        for rel in drift.PRECOMMIT_PIN_SOURCES:
            self.assertTrue(any(rel in e and "benign-mirror/gitleaks" in e for e in errors), (rel, errors))

    def test_reviewed_hook_id_under_another_publisher_rejected(self) -> None:
        errors, _ = self._parity(
            _replace(
                ".pre-commit-config.yaml",
                "      - id: check-json\n",
                "      - id: check-json\n      - id: gitleaks\n",
            )
        )
        self.assertTrue(any("gitleaks" in e and "pre-commit/pre-commit-hooks" in e for e in errors), errors)

    def test_action_inventory_is_seven_consumed_and_two_register_only(self) -> None:
        _, targets = drift.check_parity(ROOT)
        actions = {k for k, t in targets.items() if t["category"] == "github-action"}
        consumed = set()
        for wf in [
            *(ROOT / ".github" / "workflows").glob("*.yml"),
            ROOT / "templates" / "tier0-project-scaffold" / ".github" / "workflows" / "ci.yml.tmpl",
        ]:
            for line in wf.read_text(encoding="utf-8").splitlines():
                if (m := drift.USES_RE.match(line)) and "@" in m.group(1) and not m.group(1).startswith("./"):
                    consumed.add(m.group(1).split("@", 1)[0])
        self.assertEqual(len(actions & consumed), 7)
        self.assertEqual(actions - consumed, {"gitleaks/gitleaks-action", "jdx/mise-action"})


class TestFinalHeadPackageIdentity(unittest.TestCase):
    """Review 177/e4724 P1-3: the returned project and every counted file must be the requested release."""

    def _run(self, mutate: Callable[[FakeUpstream], None]) -> tuple[int, dict[str, Any]]:
        fake = FakeUpstream(_targets())
        mutate(fake)
        rc, report, _ = _main(fake)
        return rc, report

    def test_valid_equivalent_normalized_project_passes(self) -> None:
        def equivalent(f: FakeUpstream) -> None:
            release = f.pypi[("ast-grep-cli", "0.51.3")]
            release["info"]["name"] = "Ast_Grep.CLI"
            release["urls"] = [_pypi_file("ast_grep_cli-0.51.3-py3-none-macosx_11_0_arm64.whl")]

        rc, report = self._run(equivalent)
        self.assertEqual(rc, 0)
        item = _item(report, "ast_grep")
        self.assertEqual(
            (item["status"], item["evidence"]["package"], item["package_files"]), ("current", "published", 1)
        )

    def test_unrelated_project_metadata_rejected(self) -> None:
        rc, report = self._run(lambda f: f.pypi[("ruff", "0.17.6")]["info"].__setitem__("name", "not-ruff"))
        self.assertEqual(rc, 3)
        ruff = _item(report, "ruff")
        self.assertEqual((ruff["status"], ruff["evidence"]["package"]), ("identity-mismatch", "mismatched"))
        self.assertEqual(report["package_verified_count"], 4)

    def test_missing_project_name_unresolved(self) -> None:
        rc, report = self._run(lambda f: f.pypi[("ruff", "0.17.6")]["info"].pop("name"))
        self.assertEqual((rc, _item(report, "ruff")["status"]), (3, "unresolved"))

    def test_missing_empty_or_whitespace_filename_rejected_before_counting(self) -> None:
        for label, value in (("missing", None), ("empty", ""), ("whitespace", "   ")):

            def mutate(f: FakeUpstream, value: Any = value) -> None:
                entry = _pypi_file("x")
                if value is None:
                    entry.pop("filename")
                else:
                    entry["filename"] = value
                f.pypi[("ruff", "0.17.6")]["urls"] = [entry]

            with self.subTest(label):
                rc, report = self._run(mutate)
                self.assertEqual(rc, 3)
                ruff = _item(report, "ruff")
                self.assertEqual((ruff["status"], ruff["evidence"]["package"]), ("unresolved", "unresolved"))
                self.assertIsNone(ruff["package_files"])
                self.assertEqual(report["package_verified_count"], 4)

    def test_distribution_for_another_project_or_version_rejected(self) -> None:
        for name in ("other-0.17.6-py3-none-any.whl", "ruff-0.17.5-py3-none-any.whl", "ruff-0.17.6.exe"):
            with self.subTest(name):
                rc, report = self._run(
                    lambda f, n=name: f.pypi[("ruff", "0.17.6")]["urls"].append(_pypi_file(n))
                )
                self.assertEqual(rc, 3)
                self.assertIn(_item(report, "ruff")["status"], ("identity-mismatch", "unresolved"))


class TestImmutableSourceSnapshot(unittest.TestCase):
    """Review 177/e4784 P1-1: source.commit and the measured input digests name the same immutable commit."""

    def _weekly(self, repo: pathlib.Path, git_hook: Callable[[tuple[str, ...]], None] | None = None):
        real_git = drift._git

        def git(root: pathlib.Path, *args: str) -> str:
            out = real_git(root, *args)
            if git_hook is not None:
                git_hook(args)
            return out

        with tempfile.TemporaryDirectory() as tmp:
            outputs = pathlib.Path(tmp) / "github_output"
            outputs.write_text("", encoding="utf-8")
            out = pathlib.Path(tmp) / "fresh" / "upstream-drift-report.json"
            with mock.patch.object(drift, "_git", git):
                rc, report, err = _main(
                    None, repo_root=repo, json_out=out, extra=("--publish-output", str(outputs))
                )
            return rc, report, err, outputs.read_text(encoding="utf-8")

    def test_concurrent_commit_between_revision_and_tree_reads_is_unpublishable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp)))
            named = _git(repo, "rev-parse", "HEAD").strip()
            with (repo / "mise.toml").open("a", encoding="utf-8") as fh:
                fh.write("# formatting-only change committed concurrently\n")
            moved: list[str] = []

            def commit_after_revision(args: tuple[str, ...]) -> None:
                if args[:1] == ("rev-parse",) and not moved:
                    _git(repo, "commit", "-q", "--no-verify", "-am", "concurrent")
                    moved.append(_git(repo, "rev-parse", "HEAD").strip())

            rc, report, err, handoff = self._weekly(repo, commit_after_revision)
        self.assertEqual(len(moved), 1)
        self.assertNotEqual(moved[0], named)
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE, err)
        self.assertIsNone(report)
        self.assertEqual(handoff, "")
        self.assertIn("mise.toml", err)

    def test_stable_checkout_names_the_commit_its_digests_measure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp)))
            rc, report, err, handoff = self._weekly(repo)
            head = _git(repo, "rev-parse", "HEAD").strip()
            committed = {}
            for entry in report["inputs"]:
                blob = subprocess.run(
                    ["git", "show", f"{head}:{entry['path']}"], cwd=repo, capture_output=True
                )
                committed[entry["path"]] = (
                    hashlib.sha256(blob.stdout).hexdigest() if blob.returncode == 0 else None
                )
        self.assertEqual(rc, 0, err)
        self.assertEqual(report["source"]["commit"], head)
        self.assertEqual({e["path"]: e["sha256"] for e in report["inputs"]}, committed)
        self.assertIn("report-path=", handoff)


class TestWheelBuildTag(unittest.TestCase):
    """Review 177/e4784 P1-3: a wheel's optional build tag must start with a digit to be credited."""

    def _only_ruff_file(self, filename: str) -> tuple[int, dict[str, Any]]:
        fake = FakeUpstream(_targets())
        fake.pypi[("ruff", "0.17.6")]["urls"] = [_pypi_file(filename)]
        rc, report, _ = _main(fake)
        return rc, report

    def test_malformed_build_tag_is_not_a_usable_file(self) -> None:
        for name in ("ruff-0.17.6-preview-py3-none-any.whl", "ruff-0.17.6-_1-py3-none-any.whl"):
            with self.subTest(name):
                rc, report = self._only_ruff_file(name)
                self.assertEqual(rc, 3)
                ruff = _item(report, "ruff")
                self.assertEqual((ruff["status"], ruff["evidence"]["package"]), ("unresolved", "unresolved"))
                self.assertIsNone(ruff["package_files"])
                self.assertEqual((report["package_verified_count"], report["integrity_failed_count"]), (4, 1))

    def test_valid_numeric_build_tag_and_untagged_wheel_are_credited(self) -> None:
        for name in (
            "ruff-0.17.6-1-py3-none-any.whl",
            "ruff-0.17.6-2preview-py3-none-any.whl",
            "ruff-0.17.6-py3-none-any.whl",
        ):
            with self.subTest(name):
                rc, report = self._only_ruff_file(name)
                self.assertEqual(rc, 0)
                ruff = _item(report, "ruff")
                self.assertEqual(
                    (ruff["status"], ruff["evidence"]["package"], ruff["package_files"]),
                    ("current", "published", 1),
                )
                self.assertEqual(report["package_verified_count"], 5)


def _stable_evaluation(
    repo: pathlib.Path, commit: str
) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    """Parity errors, expected inventory and input digests of the named commit, from an immutable archive."""
    with tempfile.TemporaryDirectory() as tmp:
        archive = subprocess.run(["git", "archive", commit], cwd=repo, check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=archive, check=True)
        errors, targets = drift.check_parity(pathlib.Path(tmp))
        digests = {}
        for rel in drift._input_paths(pathlib.Path(tmp)):
            path = pathlib.Path(tmp) / rel
            digests[rel] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    return errors, drift._expected_inventory(targets), digests


class TestSingleInputSnapshot(unittest.TestCase):
    """Review 177/e4856 P1-1: parity, targets and digests describe one snapshot of the named commit."""

    def _weekly(self, repo: pathlib.Path, after_parity: Callable[[], None] | None = None):
        fake = FakeUpstream(_targets())
        real_parity = drift.check_parity
        fired: list[bool] = []

        def parity(root: pathlib.Path):
            result = real_parity(root)
            if after_parity is not None and not fired:
                fired.append(True)
                after_parity()
            return result

        with tempfile.TemporaryDirectory() as tmp:
            outputs = pathlib.Path(tmp) / "github_output"
            outputs.write_text("", encoding="utf-8")
            out = pathlib.Path(tmp) / "fresh" / "upstream-drift-report.json"
            with mock.patch.object(drift, "check_parity", parity):
                rc, report, err = _main(
                    fake, repo_root=repo, json_out=out, extra=("--publish-output", str(outputs))
                )
            return rc, report, err, outputs.read_text(encoding="utf-8")

    def _assert_describes_named_commit(self, repo: pathlib.Path, report: dict[str, Any]) -> None:
        errors, inventory, digests = _stable_evaluation(repo, report["source"]["commit"])
        self.assertEqual(report["parity_errors"], errors)
        self.assertEqual(report["outcome"] == "parity-failed", bool(errors))
        self.assertEqual(report["expected_targets"], inventory)
        self.assertEqual({e["path"]: e["sha256"] for e in report["inputs"]}, digests)

    def test_stable_good_checkout_publishes_its_own_evaluation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp)))
            rc, report, err, handoff = self._weekly(repo)
            self.assertEqual((rc, report["outcome"]), (0, "pass"), err)
            self.assertEqual(report["source"]["commit"], _git(repo, "rev-parse", "HEAD").strip())
            self._assert_describes_named_commit(repo, report)
        self.assertIn("report-path=", handoff)

    def test_stable_bad_checkout_publishes_attributable_parity_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp), _replace("mise.toml", '"1.33.1"', '"1.32.0"')))
            rc, report, err, handoff = self._weekly(repo)
            self.assertEqual((rc, report["outcome"]), (1, "parity-failed"), err)
            self.assertTrue(any("mise.toml zizmor=" in e for e in report["parity_errors"]))
            self._assert_describes_named_commit(repo, report)
        self.assertIn("report-path=", handoff)

    def test_checkout_changing_after_parity_decision_never_promotes_stale_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _commit(_copy(pathlib.Path(tmp)))

            def commit_bad_pin() -> None:
                _replace("mise.toml", '"1.33.1"', '"1.32.0"')(repo)
                _git(repo, "commit", "-q", "--no-verify", "-am", "genuine pin disagreement")

            rc, report, err, handoff = self._weekly(repo, commit_bad_pin)
            if report is not None:
                self._assert_describes_named_commit(repo, report)
        self.assertEqual(rc, drift.EXIT_UNPUBLISHABLE, err)
        self.assertIsNone(report)
        self.assertEqual(handoff, "")


# Verdicts of PyPA packaging 26.3 `parse_wheel_filename` for `<project>-<version>-<build>-py3-none-any.whl`
# (None = no build field); re-checked against the live reference by the oracle test when it is importable.
BUILD_TAG_ORACLE: dict[str | None, bool] = {
    None: True,
    "1": True,
    "2preview": True,
    "3_rc1": True,
    "1.post2": True,
    "2+local": True,
    "\u0661": False,  # ARABIC-INDIC DIGIT ONE: not an ASCII digit
    "preview": False,
    "_1": False,
}


def _wheel(project: str, version: str, build: str | None) -> str:
    return (
        f"{project}-{version}-py3-none-any.whl"
        if build is None
        else f"{project}-{version}-{build}-py3-none-any.whl"
    )


class TestBuildTagMatchesPyPA(unittest.TestCase):
    """Review 177/e4856 P1-3: build-tag acceptance agrees with packaging 26.3 in both credit pathways."""

    def test_oracle_table_is_packaging_26_3(self) -> None:
        try:
            import packaging
            from packaging.utils import InvalidWheelFilename, parse_wheel_filename
        except ImportError:
            self.skipTest("packaging==26.3 not importable; run under `uv run --with packaging==26.3`")
        if packaging.__version__ != "26.3":
            self.skipTest(f"packaging {packaging.__version__} is not the pinned 26.3 oracle")
        for build, accepted in BUILD_TAG_ORACLE.items():
            for project, version in (("ruff", "0.17.6"), ("prek", "0.5.12")):
                with self.subTest(project=project, build=build):
                    try:
                        parse_wheel_filename(_wheel(project, version, build))
                        verdict = True
                    except InvalidWheelFilename:
                        verdict = False
                    self.assertEqual(verdict, accepted)

    def test_package_pathway_credits_exactly_the_oracle_accepted_wheels(self) -> None:
        for build, accepted in BUILD_TAG_ORACLE.items():
            name = _wheel("ruff", "0.17.6", build)
            with self.subTest(build=build):
                fake = FakeUpstream(_targets())
                entry = _pypi_file(name)
                fake.pypi[("ruff", "0.17.6")]["urls"] = [entry]
                rc, report, _ = _main(fake)
                ruff = _item(report, "ruff")
                if accepted:
                    digest = hashlib.sha256(f"{entry['digests']['sha256']}  {name}\n".encode()).hexdigest()
                    self.assertEqual(rc, 0)
                    self.assertEqual((ruff["status"], ruff["evidence"]["package"]), ("current", "published"))
                    self.assertEqual((ruff["package_files"], ruff["package_digest"]), (1, digest))
                    self.assertEqual(report["package_verified_count"], 5)
                else:
                    self.assertEqual(rc, 3)
                    self.assertEqual(
                        (ruff["status"], ruff["evidence"]["package"]), ("unresolved", "unresolved")
                    )
                    self.assertEqual((ruff["package_files"], ruff["package_digest"]), (None, None))
                    self.assertEqual(report["package_verified_count"], 4)

    def test_provenance_pathway_requests_and_credits_only_oracle_accepted_wheels(self) -> None:
        for build, accepted in BUILD_TAG_ORACLE.items():
            name = _wheel("prek", "0.5.12", build)
            with self.subTest(build=build):
                fake = FakeUpstream(_targets())
                entry = _pypi_file(name)
                fake.pypi[("prek", "0.5.12")]["urls"] = [entry]
                fake.provenance = {
                    ("prek", "0.5.12", name): _provenance("j178/prek", name, entry["digests"]["sha256"])
                }
                requests: list[str] = []
                real_get = fake.pypi_get

                def counting_get(
                    path: str, real_get: Callable[[str], Any] = real_get, requests: list[str] = requests
                ) -> Any:
                    if path.startswith("integrity/"):
                        requests.append(path)
                    return real_get(path)

                fake.pypi_get = counting_get
                rc, report, _ = _main(fake)
                prek = _item(report, "prek")
                if accepted:
                    self.assertEqual(rc, 0)
                    self.assertEqual(requests, [f"integrity/prek/0.5.12/{name}/provenance"])
                    self.assertEqual(
                        (prek["evidence"]["package"], prek["package_files"]), ("provenance-verified", 1)
                    )
                    self.assertEqual(report["provenance_verified_count"], 1)
                else:
                    self.assertEqual(rc, 3)
                    self.assertEqual(requests, [])
                    self.assertEqual(
                        (prek["evidence"]["package"], prek["package_files"]), ("unresolved", None)
                    )
                    self.assertEqual(report["provenance_verified_count"], 0)


class TestOfflineFloatingRefs(unittest.TestCase):
    """Rule 4 (offline): floating refs and divergent pre-commit pins are rejected before review."""

    def _mutated(self, rel: str, old: str, new: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            errors, _ = drift.check_parity(_copy(pathlib.Path(tmp), _replace(rel, old, new)))
        return errors

    def test_mise_floating_prefix_rejected(self) -> None:
        errors = self._mutated("mise.toml", 'ruff = "0.17.6"', 'ruff = "0.17"')
        self.assertTrue(any("mise.toml ruff='0.17'" in e and "exact" in e for e in errors), errors)

    def test_precommit_floating_rev_rejected(self) -> None:
        errors = self._mutated(
            ".pre-commit-config.yaml",
            "rev: 9026c9127e153371d7a78dfcb0c45ae2046a3d10  # frozen: v0.17.6",
            "rev: v0.17.6",
        )
        self.assertTrue(any("floating pre-commit rev" in e for e in errors), errors)

    def test_template_precommit_divergence_rejected(self) -> None:
        errors = self._mutated(
            "templates/tier0-project-scaffold/.pre-commit-config.yaml.tmpl",
            "3e8a8703264a2f4a69428a0aa4dcb512790b2c8c",
            "0" * 40,
        )
        self.assertTrue(any("pre-commit/pre-commit-hooks" in e and "diverges" in e for e in errors), errors)


class TestPinnedToolResolution(unittest.TestCase):
    """Rule 1/4: scaffold sub-gates run the manifest-pinned binary from mise's resolved data dir."""

    @staticmethod
    def _fake_installs(data_dir: pathlib.Path) -> None:
        # Two real versions: lexical reverse order would pick 0.9.0 over the pinned 0.17.6.
        for rel in ("ruff/0.9.0/ruff", "ruff/0.17.6/ruff-aarch64-apple-darwin/ruff"):
            exe = data_dir / "installs" / rel
            exe.parent.mkdir(parents=True)
            exe.write_text("#!/bin/sh\n", encoding="utf-8")
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    def _resolve_with(self, env: dict[str, str]) -> str | None:
        scrubbed = {k: v for k, v in os.environ.items() if k not in ("MISE_DATA_DIR", "XDG_DATA_HOME")}
        with mock.patch.dict(os.environ, {**scrubbed, "PATH": os.defpath, **env}, clear=True):
            return _resolve_tool("ruff")

    def test_default_data_dir_picks_manifest_pin_not_lexical_max(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp) / "home"
            self._fake_installs(home / ".local" / "share" / "mise")
            resolved = self._resolve_with({"HOME": str(home)})
        self.assertIsNotNone(resolved)
        self.assertIn("/0.17.6/", resolved)

    def test_redirected_data_dir_is_honored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            relocated = pathlib.Path(tmp) / "relocated-mise"
            self._fake_installs(relocated)
            resolved = self._resolve_with(
                {"HOME": str(pathlib.Path(tmp) / "empty-home"), "MISE_DATA_DIR": str(relocated)}
            )
        self.assertIsNotNone(resolved)
        self.assertIn("relocated-mise/installs/ruff/0.17.6/", resolved)


if __name__ == "__main__":
    unittest.main()
