"""Fail-closed upstream pin identity, floating-ref, and drift-receipt gates (ADR-0003)."""

from __future__ import annotations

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
from contextlib import redirect_stderr, redirect_stdout
from typing import Any
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import check_upstream_drift as drift  # noqa: E402
from test_scaffold_and_overlays import _resolve_tool  # noqa: E402

_REPO = r"([^/]+/[^/]+)"


class FakeUpstream:
    """In-memory GitHub API double built from the control plane's own reviewed pins."""

    def __init__(self, targets: dict[str, dict[str, Any]]) -> None:
        self.meta: dict[str, dict[str, Any]] = {}
        self.refs: dict[tuple[str, str], str] = {}
        self.latest: dict[str, str] = {}
        self.unreachable: set[str] = set()
        for idx, entry in enumerate(sorted(targets.values(), key=lambda e: (e["repo"], e["pinned"]))):
            repo = entry["repo"]
            self.meta[repo] = {"full_name": repo, "archived": False, "disabled": False, "fork": False}
            self.latest.setdefault(repo, entry["pinned"])
            self.refs[(repo, entry["pinned"])] = entry.get("expected_sha") or f"{idx:040x}"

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

    def _latest(self, m: re.Match[str]) -> dict[str, str] | None:
        tag = self.latest.get(m.group(1))
        return {"tag_name": tag, "published_at": "2026-11-29T00:00:00Z"} if tag else None


def _targets() -> dict[str, dict[str, Any]]:
    errors, targets = drift.check_parity(ROOT)
    assert errors == [], errors
    return targets


def _run_online(fake: FakeUpstream, repo_root: pathlib.Path = ROOT, parity: bool = True):
    with tempfile.TemporaryDirectory() as tmp:
        report_path = pathlib.Path(tmp) / "report.json"
        argv = ["--repo-root", str(repo_root), "--online", "--json-out", str(report_path)]
        if parity:
            argv.append("--check-parity")
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(drift, "_api_get", fake),
            mock.patch.object(drift, "_ls_remote_tags", fake.ls_remote),
            mock.patch.object(drift, "_query_pypi", return_value=""),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            rc = drift.main(argv)
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else None
    return rc, report, err.getvalue()


def _item(report: dict[str, Any], name: str) -> dict[str, Any]:
    return next(i for i in report["items"] if i["name"] == name)


class TestOnlinePinIdentityReceipt(unittest.TestCase):
    """Rule 3/4: the online receipt is fresh, nonempty, bound to a commit, and identity-verified."""

    def test_passing_control_every_pin_identity_verified(self) -> None:
        targets = _targets()
        with mock.patch.dict(os.environ, {"GITHUB_SHA": "ab" * 20}):
            rc, report, err = _run_online(FakeUpstream(targets))
        self.assertEqual(rc, 0, err)
        self.assertEqual(report["checked_count"], len(targets))
        self.assertGreater(report["checked_count"], 0)
        self.assertEqual(report["verified_count"], report["checked_count"])
        self.assertEqual(report["integrity_failed_count"], 0)
        self.assertEqual(report["source_commit"], "ab" * 20)
        self.assertTrue(report["generated_at_utc"].endswith("Z"))
        self.assertTrue(all(i["status"] == "current" for i in report["items"]), report["items"])
        hooks = _item(report, "pre-commit:pre-commit/pre-commit-hooks")
        self.assertEqual(hooks["resolved_commit"], "3e8a8703264a2f4a69428a0aa4dcb512790b2c8c")
        trivy_action = _item(report, "aquasecurity/trivy-action")
        self.assertEqual(trivy_action["resolved_commit"], "ed142fd0673e97e23eac54620cfb913e5ce36c25")

    def test_lookup_failure_is_not_a_success_receipt(self) -> None:
        # Reproduces hosted weekly run 46577797449: trivy lookups failed yet the job succeeded.
        fake = FakeUpstream(_targets())
        fake.unreachable.add("repos/aquasecurity/trivy")
        rc, report, err = _run_online(fake)
        self.assertEqual(rc, 3)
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
        rc, report, err = _run_online(fake)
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
        rc, report, _ = _run_online(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "jdx/mise-action")["status"], "archived")

    def test_moved_or_forked_upstream_rejected_as_non_canonical(self) -> None:
        fake = FakeUpstream(_targets())
        fake.meta["xerj-org/xerj"]["full_name"] = "someone-else/xerj"
        fake.meta["j178/prek"]["fork"] = True
        rc, report, _ = _run_online(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "xerj")["status"], "non-canonical")
        self.assertEqual(_item(report, "prek")["status"], "non-canonical")

    def test_withdrawn_tag_rejected(self) -> None:
        targets = _targets()
        fake = FakeUpstream(targets)
        for key in [k for k in fake.refs if k[0] == "gitleaks/gitleaks"]:
            del fake.refs[key]  # upstream withdrew the release tag (both `8.30.1` and `v8.30.1` spellings)
        rc, report, _ = _run_online(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "gitleaks")["status"], "pin-withdrawn")
        self.assertEqual(_item(report, "pre-commit:gitleaks/gitleaks")["status"], "pin-withdrawn")

    def test_repointed_tag_rejected_as_identity_mismatch(self) -> None:
        targets = _targets()
        fake = FakeUpstream(targets)
        for repo, tag in (("actions/checkout", "v7.0.1"), ("astral-sh/ruff-pre-commit", "v0.17.6")):
            self.assertIn((repo, tag), fake.refs)
            fake.refs[(repo, tag)] = "f" * 40
        rc, report, err = _run_online(fake)
        self.assertEqual(rc, 3)
        self.assertEqual(_item(report, "actions/checkout")["status"], "identity-mismatch")
        self.assertEqual(_item(report, "pre-commit:astral-sh/ruff-pre-commit")["status"], "identity-mismatch")
        self.assertIn("identity-mismatch", err)

    def test_online_mode_never_publishes_over_parity_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp) / "repo"
            shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache"))
            mise = repo / "mise.toml"
            mise.write_text(mise.read_text(encoding="utf-8").replace("1.33.1", "1.32.0"), encoding="utf-8")
            rc, report, err = _run_online(FakeUpstream(_targets()), repo_root=repo, parity=False)
        self.assertEqual(rc, 1)
        self.assertIsNone(report)
        self.assertIn("mise.toml zizmor=", err)


class TestOfflineFloatingRefs(unittest.TestCase):
    """Rule 4 (offline): floating refs and divergent pre-commit pins are rejected before review."""

    def _mutated(self, rel: str, old: str, new: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp) / "repo"
            shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache"))
            path = repo / rel
            text = path.read_text(encoding="utf-8")
            self.assertIn(old, text)
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            errors, _ = drift.check_parity(repo)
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
