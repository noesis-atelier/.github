"""Automated unittest suite validating SPDX overlays, STUDIO_ORG_MANIFEST, workflows & 4-overlay scaffold."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_upstream_drift as drift  # noqa: E402
import scaffold_tier0_repo as scaffold  # noqa: E402

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
OVERLAY_IDS = [
    "illustration-learning",
    "touchdesigner-creative-av",
    "compounding-research",
    "personal-utilities",
]
CLAUDE_AGENT_FILES = (
    "code-intel-verifier.md",
    "readonly-gatekeeper.md",
    "tier0-architect.md",
)
DRIFT_PARITY_FILES = (
    "STUDIO_ORG_MANIFEST.json",
    "STARRED_DOMAIN_OVERLAYS.json",
    "upstream-map.toml",
    "UPSTREAM.md",
    "mise.toml",
    "pyproject.toml",
    ".pre-commit-config.yaml",
    "templates/tier0-project-scaffold/.github/workflows/ci.yml.tmpl",
    ".github/workflows/ci.yml",
    ".github/workflows/_tier0-python-gate.yml",
    ".github/workflows/_tier0-web-creative-gate.yml",
    ".github/workflows/_tier0-security-gate.yml",
    ".github/workflows/weekly-upstream-drift.yml",
)
ZERO_SELF_INVENTION_HOOK_IDS = (
    "no-new-script-files",
    "no-new-executables",
    "no-new-script-types",
    "no-new-shebangs",
    "check-shebang-scripts-are-executable",
)
GIT_ENV_STRIP = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_COMMON_DIR",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_PREFIX",
)


def _clean_git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_STRIP}
    if extra:
        env.update(extra)
    return env


def _copy_allowlisted_files(
    src_root: pathlib.Path,
    dst_root: pathlib.Path,
    rel_paths: tuple[str, ...] | list[str],
) -> None:
    """Copy explicit allowlisted regular files, rejecting '..' and symlinked files or ancestors."""
    for rel in rel_paths:
        rel_path = pathlib.PurePosixPath(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts or not rel_path.parts:
            raise ValueError(f"Unsafe allowlist path: {rel!r}")
        cur = src_root
        for part in rel_path.parts:
            cur = cur / part
            if cur.is_symlink():
                raise ValueError(f"Refusing symlink segment {part!r} in {rel!r}")
        src = src_root / rel
        if not stat.S_ISREG(src.lstat().st_mode):
            raise ValueError(f"Not a regular file: {rel!r}")
        dst = dst_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst, follow_symlinks=False)


def _resolve_tool(name: str) -> str | None:
    """Resolve real binary, bypassing interactive mise shims in untrusted temp dirs."""
    mise_installs = pathlib.Path.home() / ".local" / "share" / "mise" / "installs"
    if mise_installs.is_dir():
        candidates = sorted(mise_installs.glob(f"**/{name}"), reverse=True)
        for cand in candidates:
            if cand.is_file() and cand.stat().st_mode & 0o111:
                return str(cand)
    return shutil.which(name)


def _read_regular_text(path: pathlib.Path, root: pathlib.Path) -> str:
    scaffold._validate_regular_repo_file(path, root)
    return path.read_text(encoding="utf-8")


class TestStudioOrgControlPlane(unittest.TestCase):
    def test_starred_overlays_spdx_firewall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = pathlib.Path(tmp) / "repo"
            tmp_repo.mkdir()
            _copy_allowlisted_files(ROOT, tmp_repo, ["STARRED_DOMAIN_OVERLAYS.json"])
            overlays = scaffold.load_json(tmp_repo / "STARRED_DOMAIN_OVERLAYS.json")
        summary = overlays["audit_summary"]
        self.assertEqual(summary["total_starred"], 644)
        self.assertGreater(summary["osi_verified_count"], 500)
        self.assertEqual(summary["osi_verified_count"] + summary["rejected_count"], 644)
        self.assertEqual(set(overlays["overlays"].keys()), set(OVERLAY_IDS))

        rejected_names = {r["repo"] for r in overlays["rejected_repos"]}
        self.assertIn("PriorLabs/TabPFN", rejected_names)
        self.assertIn("catchorg/Catch2", rejected_names)
        self.assertIn("Z3Prover/z3", rejected_names)

        for oid in OVERLAY_IDS:
            ov = overlays["overlays"][oid]
            self.assertGreater(ov["winner_count"], 10, f"Too few winners in {oid}")
            for w in ov["winners"]:
                self.assertIn(w["spdx"], scaffold.OSI_ALLOWLIST)
                self.assertNotIn(w["repo"], rejected_names)
                self.assertNotIn("BSL", w["spdx"])
                self.assertNotIn("ELv2", w["spdx"])
                self.assertNotEqual(w["spdx"], "NOASSERTION")

    def test_studio_org_manifest_two_tier_hybrid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = pathlib.Path(tmp) / "repo"
            tmp_repo.mkdir()
            _copy_allowlisted_files(ROOT, tmp_repo, ["STUDIO_ORG_MANIFEST.json"])
            manifest = scaffold.load_json(tmp_repo / "STUDIO_ORG_MANIFEST.json")
        self.assertEqual(manifest["org_slug"], "noesis-atelier")
        self.assertEqual(manifest["architecture_model"]["adr"], "ADR-0001")
        self.assertEqual(manifest["architecture_model"]["tier_1_public_open_core"]["visibility"], "PUBLIC")
        self.assertEqual(
            set(manifest["architecture_model"]["tier_1_public_open_core"]["repositories"]),
            {
                "noesis-atelier/.github",
                "noesis-atelier/compounding-research",
                "noesis-atelier/week9-pixel-studio",
                "noesis-atelier/week10-sound-studio",
                "noesis-atelier/week11-sound-lab",
                "noesis-atelier/week12-text-studio",
            },
        )
        self.assertEqual(
            manifest["architecture_model"]["tier_2_private_domain_vault"]["visibility"],
            "PRIVATE",
        )
        self.assertEqual(
            set(manifest["architecture_model"]["tier_2_private_domain_vault"]["repositories"]),
            {
                "noesis-atelier/td-studio",
                "noesis-atelier/illustration-studio",
                "noesis-atelier/study-harness",
                "noesis-atelier/librarium",
                "noesis-atelier/librarium-course",
                "noesis-atelier/phoyo",
                "noesis-atelier/nas-ops",
            },
        )
        self.assertEqual(manifest["tier0_foundation_rule"]["orca_version_pin"], "1.4.315")
        self.assertEqual(manifest["tier0_foundation_rule"]["agents_md_max_bytes"], 20000)
        self.assertEqual(manifest["tier0_foundation_rule"]["agents_md_max_lines"], 45)
        self.assertEqual(manifest["tier0_foundation_rule"]["agents_md_max_chars"], 1600)
        self.assertTrue(manifest["tier0_foundation_rule"]["agents_md_forbid_html_comments"])
        self.assertEqual(manifest["tier0_foundation_rule"]["mcp_parity"]["parity_count"], "6/6")
        self.assertEqual(manifest["tier0_foundation_rule"]["runtime_workers"]["parity_required"], "3/3")
        self.assertEqual(
            manifest["tier0_foundation_rule"]["retired_shims"],
            ["omp", "qmd", "omc", "omx", "muse", "dsh"],
        )
        self.assertNotIn("omniroute", manifest["tier0_foundation_rule"]["retired_shims"])
        self.assertNotIn("omp", manifest["pinned_toolchain"])
        self.assertEqual(manifest["pinned_toolchain"]["opencode"], "2.4.3")
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["noesis"],
            "b7361423998d6c900b5736c442ca3d7c6371cffb",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["sota_harness"],
            "d319f44cb3fe2500a8cf6daa8e02fa31aae590a1",
        )
        self.assertNotIn("mac_sota_ecosystem", manifest["verified_ecosystem_commits"])
        self.assertNotIn("agy_sota_convergence", manifest["verified_ecosystem_commits"])
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["native_agent_stack_dot_github"],
            "fff892d43206a6b14fb5d9f5c2c96dada0ce7351",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["compounding_research"],
            "83404715ca1e371786ef33ce8ac48eb0c55a8107",
        )
        self.assertEqual(manifest["verified_ecosystem_commits"]["compounding_research_adr"], "ADR-0010")
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["week9_pixel_studio"],
            "bd9105897ffaf23aa07eaa4261c450e7b141b425",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["week10_sound_studio"],
            "cd19a4d5d44767376cce53ca2216cdb210f78339",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["week11_sound_lab"],
            "48c514a506036e5253f6c4ffa8db16c3d85c432c",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["week12_text_studio"],
            "97b7342b58dd219fdc6af4e9d044b331bd990c0a",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["td_studio"],
            "b7b5ed443c83372cc7ba2512f5f8267fe9f88dc7",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["illustration_studio"],
            "90e65fc789ef2a42845dc9186a079f635428b613",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["study_harness"],
            "a302141abf46573fb3e8443538eb201f2f1ff322",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["librarium"],
            "fd35731ccc047c24163265c501a264787b8c8d31",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["librarium_course"],
            "cbc88d3921d3ba41ad6a2cfbb3b884c2eae54ff4",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["nas_ops"],
            "dcc0c4ed0d424d8e834df90d9b27e4b5b1c99e6e",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["phoyo"],
            "3dcf83040d78c28ade90ad4418a7f828d64a8541",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["ai_systems_lab"],
            "38b4097a4def202c49d1db21a6fb97e7c3afdd3a",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["systems_design_lab"],
            "91731793c4c468818f9949f3693badf8b81f6cdb",
        )
        self.assertEqual(
            manifest["verified_ecosystem_commits"]["personal_studio"],
            "fbb862c5616119dfdf75ec722cc66c996d63ba9e",
        )
        t2_vault = manifest["architecture_model"]["tier_2_private_domain_vault"]
        guards = t2_vault["archived_anti_squatting_guards"]
        self.assertEqual(guards[0]["repo"], "noesis-atelier/ai-systems-lab")
        self.assertTrue(guards[0]["archived"])
        self.assertEqual(guards[0]["disk_usage_kb"], 0)
        self.assertEqual(manifest["two_ecosystem_boundary"]["adr"], "ADR-0002")
        self.assertEqual(
            manifest["two_ecosystem_boundary"]["ecosystem_1_trading_isolated"]["sole_ecosystem_2_interface"][
                "schema_version"
            ],
            "tier0.conviction-universe-rank.v1",
        )
        self.assertEqual(
            set(manifest["harness_profiles"]["profiles"].keys()),
            {"light", "standard", "advanced"},
        )
        self.assertIn(
            "noesis-atelier/nas-ops", manifest["harness_profiles"]["profiles"]["light"]["repositories"]
        )
        self.assertIn(
            "noesis-atelier/week9-pixel-studio",
            manifest["harness_profiles"]["profiles"]["standard"]["repositories"],
        )
        self.assertIn(
            "noesis-atelier/illustration-studio",
            manifest["harness_profiles"]["profiles"]["advanced"]["repositories"],
        )
        self.assertIn(
            "noesis-atelier/study-harness",
            manifest["harness_profiles"]["profiles"]["advanced"]["repositories"],
        )
        self.assertTrue((ROOT / "docs" / "WORKSPACE_TOPOLOGY.md").is_file())
        self.assertTrue(
            (
                ROOT
                / "docs"
                / "adr"
                / "ADR-0002-two-ecosystem-isolation-and-proportional-harness-profiles.md"
            ).is_file()
        )
        self.assertIn("ADR-0002", _read_regular_text(ROOT / "docs" / "adr" / "CATALOG.md", ROOT))
        self.assertFalse((ROOT / ".omp").exists())
        oc_raw = _read_regular_text(ROOT / "opencode.json", ROOT).lower()
        for retired in ("oh-my-pi", "qmd", "dsh"):
            self.assertNotIn(retired, oc_raw)
        scaffold.validate_manifest_and_repo(ROOT)

    def test_workflows_sha_pinned_and_hardened(self) -> None:
        wf_dir = ROOT / ".github" / "workflows"
        scaffold._validate_regular_repo_dir(wf_dir, ROOT)
        expected = {
            "_tier0-python-gate.yml",
            "_tier0-web-creative-gate.yml",
            "_tier0-security-gate.yml",
            "ci.yml",
            "weekly-upstream-drift.yml",
        }
        self.assertEqual({p.name for p in wf_dir.glob("*.yml")}, expected)
        for wf in sorted(wf_dir.glob("*.yml")):
            text = _read_regular_text(wf, ROOT)
            self.assertIn("permissions: {}", text, f"Missing top-level permissions: {{}} in {wf.name}")
            if wf.name.startswith("_tier0-") or wf.name == "weekly-upstream-drift.yml":
                self.assertIn("workflow_call:" if wf.name.startswith("_tier0-") else "schedule:", text)
                self.assertIn("step-security/harden-runner@", text)
            for match in re.finditer(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", text, re.MULTILINE):
                ref = match.group(1)
                if ref.startswith(("./.github/workflows/", "$/.github/workflows/")):
                    continue
                self.assertIn("@", ref, f"Unpinned action in {wf.name}: {ref}")
                sha = ref.split("@", 1)[1]
                self.assertRegex(sha, SHA40_RE, f"Non-40-char SHA in {wf.name}: {ref}")

    def test_scaffold_generation_all_four_overlays(self) -> None:
        ruff_bin = _resolve_tool("ruff")
        ast_bin = _resolve_tool("ast-grep")
        gitleaks_bin = _resolve_tool("gitleaks")
        zizmor_bin = _resolve_tool("zizmor")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            for oid in OVERLAY_IDS:
                target = tmp_path / f"proj-{oid}"
                out = scaffold.scaffold_project(
                    name=f"demo-{oid}",
                    overlay_id=oid,
                    output_dir=target,
                    org_slug="studio-org-test",
                )
                self.assertEqual(out, target.resolve())
                scaffold.validate_manifest_and_repo(target)

                # Explicit LLM-Native foundation checks
                self.assertTrue((target / "UPSTREAM.md").is_file())
                self.assertTrue((target / "upstream-map.toml").is_file())
                self.assertTrue((target / "UPSTREAM_SKILLS_LOCK.json").is_file())
                self.assertTrue((target / "mise.toml").is_file())
                self.assertTrue((target / "justfile").is_file())
                self.assertTrue((target / ".pre-commit-config.yaml").is_file())
                self.assertTrue((target / "rules" / "zero_self_invention.yml").is_file())
                self.assertTrue((target / ".gitleaks.toml").is_file())
                self.assertTrue((target / "orca.yaml").is_file())
                self.assertIn("1.4.315", _read_regular_text(target / "orca.yaml", target))
                self.assertTrue((target / "docs" / "adr" / "CATALOG.md").is_file())
                ci_text = _read_regular_text(target / ".github" / "workflows" / "ci.yml", target)
                self.assertIn("aquasecurity/trivy-action@", ci_text)
                self.assertIn("AGENTS.md", ci_text)
                tomllib.loads(_read_regular_text(target / "upstream-map.toml", target))
                tomllib.loads(_read_regular_text(target / "mise.toml", target))
                json.loads(_read_regular_text(target / "UPSTREAM_SKILLS_LOCK.json", target))

                # Run generated smoke unittest
                res_test = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                    cwd=target,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res_test.returncode, 0, res_test.stdout + res_test.stderr)

                if ruff_bin:
                    res_ruff = subprocess.run(
                        [ruff_bin, "check", "."], cwd=target, capture_output=True, text=True, check=False
                    )
                    self.assertEqual(res_ruff.returncode, 0, res_ruff.stdout + res_ruff.stderr)
                if ast_bin:
                    res_ast = subprocess.run(
                        [ast_bin, "scan", "--config", "sgconfig.yml"],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res_ast.returncode, 0, res_ast.stdout + res_ast.stderr)
                if gitleaks_bin:
                    res_gl = subprocess.run(
                        [gitleaks_bin, "dir", "--redact", "."],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res_gl.returncode, 0, res_gl.stdout + res_gl.stderr)
                if zizmor_bin:
                    res_zm = subprocess.run(
                        [zizmor_bin, "--strict-collection", "--offline", ".github/workflows/"],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res_zm.returncode, 0, res_zm.stdout + res_zm.stderr)

    def test_scaffold_profiles_light_standard_advanced(self) -> None:
        ruff_bin = _resolve_tool("ruff")
        gitleaks_bin = _resolve_tool("gitleaks")
        zizmor_bin = _resolve_tool("zizmor")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            for profile in ("light", "standard", "advanced"):
                target = tmp_path / f"prof-{profile}"
                out = scaffold.scaffold_project(
                    name=f"demo-{profile}",
                    overlay_id="personal-utilities",
                    output_dir=target,
                    profile=profile,
                )
                self.assertEqual(out, target.resolve())
                scaffold.validate_manifest_and_repo(target, profile=profile)

                if profile == "light":
                    self.assertLessEqual((target / "AGENTS.md").stat().st_size, 2000)
                    for omitted in (
                        ".mcp.json",
                        ".claude",
                        ".codex",
                        ".gemini",
                        ".pi",
                        "opencode.json",
                        "orca.yaml",
                    ):
                        self.assertFalse(
                            (target / omitted).exists(), f"{omitted} must not exist in light profile"
                        )
                elif profile == "standard":
                    self.assertTrue((target / "mise.toml").is_file())
                    self.assertTrue((target / ".github" / "workflows" / "ci.yml").is_file())
                    for omitted in (".mcp.json", ".claude/agents", "opencode.json", "orca.yaml"):
                        self.assertFalse(
                            (target / omitted).exists(), f"{omitted} must not exist in standard profile"
                        )
                else:
                    self.assertTrue((target / ".mcp.json").is_file())
                    self.assertTrue((target / "orca.yaml").is_file())
                    self.assertTrue((target / "rules" / "zero_self_invention.yml").is_file())

                res_test = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                    cwd=target,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res_test.returncode, 0, res_test.stdout + res_test.stderr)
                if ruff_bin:
                    res_ruff = subprocess.run(
                        [ruff_bin, "check", "--no-cache", "."],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res_ruff.returncode, 0, res_ruff.stdout + res_ruff.stderr)
                if gitleaks_bin:
                    res_gl = subprocess.run(
                        [gitleaks_bin, "dir", "--redact", "."],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res_gl.returncode, 0, res_gl.stdout + res_gl.stderr)
                if profile in ("standard", "advanced") and zizmor_bin:
                    res_zm = subprocess.run(
                        [zizmor_bin, "--strict-collection", "--offline", ".github/workflows/"],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res_zm.returncode, 0, res_zm.stdout + res_zm.stderr)
                ast_bin = _resolve_tool("ast-grep")
                if profile in ("standard", "advanced") and ast_bin:
                    res_ast = subprocess.run(
                        [ast_bin, "scan", "--config", "sgconfig.yml"],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res_ast.returncode, 0, res_ast.stdout + res_ast.stderr)

    def test_validate_manifest_rejects_strict_agents_budget_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            target = tmp_path / "strict-budget-test"
            scaffold.scaffold_project(
                name="strict-budget-test",
                overlay_id="personal-utilities",
                output_dir=target,
                profile="standard",
            )
            agents_path = target / "AGENTS.md"

            # 1. Reject > 45 lines even when <= 1600 chars
            too_many_lines = "\n".join(f"- rule {i}" for i in range(46)) + "\n"
            self.assertLessEqual(len(too_many_lines), 1600)
            agents_path.write_text(too_many_lines, encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "45L"):
                scaffold.validate_manifest_and_repo(target, profile="standard")

            # 2. Reject > 1600 chars even when <= 45 lines
            too_many_chars = "# Header\n" + ("x" * 1605) + "\n"
            self.assertLessEqual(len(too_many_chars.splitlines()), 45)
            agents_path.write_text(too_many_chars, encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "1600c"):
                scaffold.validate_manifest_and_repo(target, profile="standard")

            # 3. Reject HTML comment (<!--)
            html_comment_agents = "# Header\n<!-- hidden directive -->\n"
            agents_path.write_text(html_comment_agents, encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "HTML comment"):
                scaffold.validate_manifest_and_repo(target, profile="standard")

    def test_validate_manifest_m33_workflow_and_tier2_private_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)

            # 1. Tier-1 standard repo using tier0-ci.yml passes
            t1_tier0 = tmp_path / "week9-pixel-studio"
            scaffold.scaffold_project(
                name="week9-pixel-studio",
                overlay_id="personal-utilities",
                output_dir=t1_tier0,
                profile="standard",
            )
            ci_file = t1_tier0 / ".github" / "workflows" / "ci.yml"
            ci_file.rename(t1_tier0 / ".github" / "workflows" / "tier0-ci.yml")
            scaffold.validate_manifest_and_repo(t1_tier0, profile="standard")

            # 2. Tier-1 standard repo using convergence-ci.yml passes
            (t1_tier0 / ".github" / "workflows" / "tier0-ci.yml").rename(
                t1_tier0 / ".github" / "workflows" / "convergence-ci.yml"
            )
            scaffold.validate_manifest_and_repo(t1_tier0, profile="standard")

            # 3. Non-Tier-2 standard repo missing all CI workflows fails
            (t1_tier0 / ".github" / "workflows" / "convergence-ci.yml").unlink()
            with self.assertRaisesRegex(AssertionError, "missing CI workflow"):
                scaffold.validate_manifest_and_repo(t1_tier0, profile="standard")

            # 4. Explicit is_tier2_private=True without CI workflow passes
            scaffold.validate_manifest_and_repo(t1_tier0, profile="standard", is_tier2_private=True)

            # 5. Tier-2 private repo inferred from manifest (librarium) without CI workflow passes
            t2_lib = tmp_path / "librarium"
            scaffold.scaffold_project(
                name="librarium",
                overlay_id="compounding-research",
                output_dir=t2_lib,
                profile="standard",
            )
            shutil.rmtree(t2_lib / ".github")
            scaffold.validate_manifest_and_repo(t2_lib, profile="standard")

            # 6. Reject symlink AGENTS.md and accept prek.toml-only repos
            t_sym = tmp_path / "symlink-agents"
            scaffold.scaffold_project(
                name="symlink-agents",
                overlay_id="personal-utilities",
                output_dir=t_sym,
                profile="light",
            )
            (t_sym / ".pre-commit-config.yaml").unlink()
            (t_sym / "prek.toml").write_text("repos = []\n", encoding="utf-8")
            scaffold.validate_manifest_and_repo(t_sym, profile="light", is_tier2_private=True)

            outside = tmp_path / "outside.md"
            outside.write_text("# Outside\n", encoding="utf-8")
            (t_sym / "AGENTS.md").unlink()
            (t_sym / "AGENTS.md").symlink_to(outside)
            with self.assertRaisesRegex(AssertionError, "symlink"):
                scaffold.validate_manifest_and_repo(t_sym, profile="light", is_tier2_private=True)

    def test_upstream_drift_parity_and_negative_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = pathlib.Path(tmp) / "repo"
            tmp_repo.mkdir()
            _copy_allowlisted_files(ROOT, tmp_repo, DRIFT_PARITY_FILES)
            clean_errors, targets = drift.check_parity(tmp_repo)
            self.assertEqual(clean_errors, [], f"Unexpected allowlist copy parity errors: {clean_errors}")
            self.assertGreaterEqual(len(targets), 15)
            mise_path = tmp_repo / "mise.toml"
            mise_path.write_text(
                mise_path.read_text(encoding="utf-8").replace('ruff = "0.17"', 'ruff = "0.16"'),
                encoding="utf-8",
            )
            bad_errors, _ = drift.check_parity(tmp_repo)
            self.assertTrue(any("mise.toml ruff=" in err for err in bad_errors), bad_errors)

    def test_zero_private_tailscale_literals_in_tracked_files(self) -> None:
        tailscale_re = re.compile(
            r"(?:ts\.net|tail[0-9a-z]+\.ts\.net|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+)"
        )
        tracked = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
        hits: list[str] = []
        for rel in tracked:
            path = ROOT / rel
            if path.is_symlink() or not path.is_file():
                continue
            scaffold._validate_regular_repo_file(path, ROOT)
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for idx, line in enumerate(content.splitlines(), start=1):
                if tailscale_re.search(line):
                    hits.append(f"{rel}:{idx}: {line.strip()}")
        self.assertEqual(hits, [], f"Private Tailscale literals found: {hits}")

    def test_sync_workers_is_byte_idempotent_with_control_plane(self) -> None:
        claude_agent_rels = [f".claude/agents/{name}" for name in CLAUDE_AGENT_FILES]
        codex_agent_rels = [
            f".codex/agents/{pathlib.PurePosixPath(name).stem}.toml" for name in CLAUDE_AGENT_FILES
        ]
        checked_rels = [
            ".mcp.json",
            ".pi/mcp.json",
            ".claude/settings.json",
            ".codex/config.toml",
            ".gemini/settings.json",
            "opencode.json",
            *codex_agent_rels,
        ]
        allowlist = ["STUDIO_ORG_MANIFEST.json", *claude_agent_rels, *checked_rels]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = pathlib.Path(tmp) / "repo"
            tmp_repo.mkdir()
            _copy_allowlisted_files(ROOT, tmp_repo, allowlist)
            manifest = scaffold.load_json(tmp_repo / "STUDIO_ORG_MANIFEST.json")
            before = {rel: _read_regular_text(tmp_repo / rel, tmp_repo) for rel in checked_rels}
            scaffold.sync_runtime_workers_and_mcp(tmp_repo, manifest)
            for rel in checked_rels:
                after = _read_regular_text(tmp_repo / rel, tmp_repo)
                self.assertEqual(
                    after,
                    before[rel],
                    f"sync_runtime_workers_and_mcp drifted from committed {rel}",
                )

    def test_copy_allowlisted_files_rejects_symlinks_and_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            src = base / "src"
            dst = base / "dst"
            src.mkdir()
            dst.mkdir()
            real_dir = src / "real"
            real_dir.mkdir()
            (real_dir / "file.txt").write_text("ok\n", encoding="utf-8")
            (src / "leaf-link.txt").symlink_to(real_dir / "file.txt")
            (src / "dir-link").symlink_to(real_dir)

            with self.assertRaisesRegex(ValueError, "symlink"):
                _copy_allowlisted_files(src, dst, ["leaf-link.txt"])
            with self.assertRaisesRegex(ValueError, "symlink"):
                _copy_allowlisted_files(src, dst, ["dir-link/file.txt"])
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                _copy_allowlisted_files(src, dst, ["../escape.txt"])

    def test_scaffold_precommit_zero_self_invention_hooks(self) -> None:
        prek_bin = _resolve_tool("prek")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            for profile in ("light", "standard", "advanced"):
                target = tmp_path / f"zsi-{profile}"
                scaffold.scaffold_project(
                    name=f"demo-{profile}",
                    overlay_id="personal-utilities",
                    output_dir=target,
                    profile=profile,
                    git_init=True,
                )
                precommit_cfg = _read_regular_text(target / ".pre-commit-config.yaml", target)
                for hook_id in ZERO_SELF_INVENTION_HOOK_IDS:
                    self.assertIn(f"id: {hook_id}", precommit_cfg, f"Missing {hook_id} in {profile}")
                self.assertNotIn("{{PKG_NAME}}", precommit_cfg)
                if prek_bin:
                    val = subprocess.run(
                        [prek_bin, "validate-config", ".pre-commit-config.yaml"],
                        cwd=target,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(val.returncode, 0, val.stdout + val.stderr)
                    subprocess.run(
                        ["git", "add", "-A"],
                        cwd=target,
                        env=_clean_git_env(),
                        check=True,
                        capture_output=True,
                    )
                    run = subprocess.run(
                        [prek_bin, "run", *ZERO_SELF_INVENTION_HOOK_IDS, "--all-files"],
                        cwd=target,
                        env=_clean_git_env(),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

            # Negative fixtures against scaffolded advanced repo
            if prek_bin:
                neg = tmp_path / "zsi-advanced"
                # 1. Forbidden extension
                (neg / "extra.py").write_text("x = 1\n", encoding="utf-8")
                subprocess.run(
                    ["git", "add", "extra.py"], cwd=neg, env=_clean_git_env(), check=True, capture_output=True
                )
                r_ext = subprocess.run(
                    [prek_bin, "run", "no-new-script-files", "--all-files"],
                    cwd=neg,
                    env=_clean_git_env(),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(r_ext.returncode, 0, "Expected .py to fail no-new-script-files")
                subprocess.run(
                    ["git", "rm", "-f", "extra.py"],
                    cwd=neg,
                    env=_clean_git_env(),
                    check=True,
                    capture_output=True,
                )
                # 2. Symlink script
                (neg / "link.sh").symlink_to("scripts/bootstrap_env.sh")
                subprocess.run(
                    ["git", "add", "link.sh"], cwd=neg, env=_clean_git_env(), check=True, capture_output=True
                )
                r_sym = subprocess.run(
                    [prek_bin, "run", "no-new-script-files", "--all-files"],
                    cwd=neg,
                    env=_clean_git_env(),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(r_sym.returncode, 0, "Expected symlink .sh to fail no-new-script-files")
                subprocess.run(
                    ["git", "rm", "-f", "link.sh"],
                    cwd=neg,
                    env=_clean_git_env(),
                    check=True,
                    capture_output=True,
                )
                # 3. Executable bit on allowlisted __init__.py & stray binary
                init_py = neg / "src" / "demo_advanced" / "__init__.py"
                orig_mode = init_py.stat().st_mode
                init_py.chmod(0o755)
                r_exec = subprocess.run(
                    [prek_bin, "run", "no-new-executables", "--all-files"],
                    cwd=neg,
                    env=_clean_git_env(),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(r_exec.returncode, 0, "Expected 0755 __init__.py to fail")
                init_py.chmod(orig_mode)
                # 4. 0644 extensionless shebang
                sneaky = neg / "sneaky"
                sneaky.write_text("#!/usr/bin/env sh\necho hi\n", encoding="utf-8")
                sneaky.chmod(0o644)
                subprocess.run(
                    ["git", "add", "sneaky"], cwd=neg, env=_clean_git_env(), check=True, capture_output=True
                )
                for hook in ("no-new-shebangs", "check-shebang-scripts-are-executable"):
                    r_sh = subprocess.run(
                        [prek_bin, "run", hook, "--all-files"],
                        cwd=neg,
                        env=_clean_git_env(),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertNotEqual(r_sh.returncode, 0, f"Expected 0644 #! to fail {hook}")

    def test_ci_zsi_guard_catches_binary_shebang_and_per_vector_exec(self) -> None:
        wf_text = _read_regular_text(ROOT / ".github" / "workflows" / "_tier0-security-gate.yml", ROOT)
        self.assertIn("python3 -I - <<'PY'", wf_text)
        m = re.search(r"python3 -I - <<'PY'\n(.*?)\n          PY", wf_text, re.DOTALL)
        self.assertIsNotNone(m, "Missing inline python3 -I ZSI guard block in _tier0-security-gate.yml")
        script = "\n".join(line[10:] for line in m.group(1).splitlines())

        # Verify scaffold template isolates ZSI guard in its own read-only job before/outside repo Python
        tmpl_text = _read_regular_text(
            ROOT / "templates" / "tier0-project-scaffold" / ".github" / "workflows" / "ci.yml.tmpl",
            ROOT,
        )
        zsi_job_match = re.search(
            r"\n  zero-self-invention-guard:\n(.*?)\n  quality-and-security-gate:",
            tmpl_text,
            re.DOTALL,
        )
        self.assertIsNotNone(
            zsi_job_match,
            "ci.yml.tmpl must run zero-self-invention-guard separately from quality-and-security-gate",
        )
        zsi_job_text = zsi_job_match.group(1)
        self.assertIn("permissions:\n      contents: read", zsi_job_text)
        self.assertIn('ENABLE_ZSI_GUARD: "true"', zsi_job_text)
        self.assertIn("python3 -I - <<'PY'", zsi_job_text)
        self.assertIn("src/{{PKG_NAME}}/__init__.py", zsi_job_text)
        self.assertNotIn("uvx ", zsi_job_text)
        self.assertNotIn("unittest", zsi_job_text)
        self.assertNotIn("setup-python", zsi_job_text)

        # Positive run against current repo (isolated mode -I prevents stdlib shadowing)
        env_pos = _clean_git_env(
            {
                "ZSI_ALLOWED_SCRIPTS": (
                    "scripts/archive_worktree_env.sh\n"
                    "scripts/bootstrap_env.sh\n"
                    "scripts/check_upstream_drift.py\n"
                    "scripts/scaffold_tier0_repo.py\n"
                ),
                "ZSI_ALLOWED_EXECS": (
                    "scripts/archive_worktree_env.sh\n"
                    "scripts/bootstrap_env.sh\n"
                    "scripts/scaffold_tier0_repo.py\n"
                ),
                "ZSI_ALLOWED_SHEBANGS": (
                    "scripts/archive_worktree_env.sh\n"
                    "scripts/bootstrap_env.sh\n"
                    "scripts/check_upstream_drift.py\n"
                    "scripts/scaffold_tier0_repo.py\n"
                    "templates/tier0-project-scaffold/scripts/archive_worktree_env.sh.tmpl\n"
                    "templates/tier0-project-scaffold/scripts/bootstrap_env.sh.tmpl\n"
                ),
                "ZSI_ALLOWED_SYMLINKS": "GEMINI.md",
            }
        )
        pos = subprocess.run(
            [sys.executable, "-I", "-c", script],
            cwd=ROOT,
            env=env_pos,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(pos.returncode, 0, pos.stdout + pos.stderr)

        # Negative fixture: binary probe.png starting with #!, 100755 check_upstream_drift.py,
        # bad symlink, hostile GEMINI.md -> /etc/passwd, and shadowing subprocess.py
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp) / "neg"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, env=_clean_git_env(), check=True)
            (repo / "probe.png").write_bytes(b"#!/bin/sh\x00\x89PNG\n")
            (repo / "scripts").mkdir()
            (repo / "scripts" / "check_upstream_drift.py").write_text("# drift\n", encoding="utf-8")
            (repo / "bad-link").symlink_to("probe.png")
            (repo / "GEMINI.md").symlink_to("/etc/passwd")
            (repo / "subprocess.py").write_text("raise RuntimeError('SHADOWED')\n", encoding="utf-8")
            subprocess.run(
                ["git", "add", "probe.png", "scripts/check_upstream_drift.py", "bad-link", "GEMINI.md"],
                cwd=repo,
                env=_clean_git_env(),
                check=True,
            )
            subprocess.run(
                ["git", "update-index", "--chmod=+x", "scripts/check_upstream_drift.py"],
                cwd=repo,
                env=_clean_git_env(),
                check=True,
            )
            neg = subprocess.run(
                [sys.executable, "-I", "-c", script],
                cwd=repo,
                env=env_pos,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(neg.returncode, 0, "CI ZSI guard should reject hostile fixtures")
            self.assertNotIn("SHADOWED", neg.stderr)
            self.assertIn("probe.png", neg.stderr)
            self.assertIn("100755", neg.stderr)
            self.assertIn("bad-link", neg.stderr)
            self.assertIn("invalid GEMINI.md symlink target", neg.stderr)

    def test_scaffold_rejects_symlinked_nested_template_dir_before_rmtree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp).resolve()
            fake_root = base / "repo"
            fake_root.mkdir()
            _copy_allowlisted_files(
                ROOT,
                fake_root,
                [
                    "STUDIO_ORG_MANIFEST.json",
                    "STARRED_DOMAIN_OVERLAYS.json",
                    "sgconfig.yml",
                    "rules/zero_self_invention.yml",
                    ".gitleaks.toml",
                ],
            )
            fake_tmpl = fake_root / "templates" / "tier0-project-scaffold"
            (fake_tmpl / ".github").mkdir(parents=True)
            outside_wf = base / "outside-wf"
            outside_wf.mkdir()
            (outside_wf / "ci.yml.tmpl").write_text("name: evil\n", encoding="utf-8")
            (fake_tmpl / ".github" / "workflows").symlink_to(outside_wf)

            out_dir = base / "target"
            out_dir.mkdir()
            sentinel = out_dir / "keep.txt"
            sentinel.write_text("preserve\n", encoding="utf-8")

            with (
                mock.patch.multiple(
                    scaffold,
                    REPO_ROOT=fake_root,
                    MANIFEST_PATH=fake_root / "STUDIO_ORG_MANIFEST.json",
                    OVERLAYS_PATH=fake_root / "STARRED_DOMAIN_OVERLAYS.json",
                    TEMPLATE_DIR=fake_tmpl,
                ),
                self.assertRaisesRegex(ValueError, "symlink"),
            ):
                scaffold.scaffold_project(
                    name="demo-neg",
                    overlay_id="personal-utilities",
                    output_dir=out_dir,
                    profile="standard",
                    overwrite=True,
                )
            self.assertTrue(sentinel.is_file(), "Target directory must not be deleted on symlink failure")

            # Also verify missing required ci.yml.tmpl aborts before --overwrite rmtree
            (fake_tmpl / ".github" / "workflows").unlink()
            with (
                mock.patch.multiple(
                    scaffold,
                    REPO_ROOT=fake_root,
                    MANIFEST_PATH=fake_root / "STUDIO_ORG_MANIFEST.json",
                    OVERLAYS_PATH=fake_root / "STARRED_DOMAIN_OVERLAYS.json",
                    TEMPLATE_DIR=fake_tmpl,
                ),
                self.assertRaisesRegex(FileNotFoundError, "ci.yml.tmpl"),
            ):
                scaffold.scaffold_project(
                    name="demo-neg",
                    overlay_id="personal-utilities",
                    output_dir=out_dir,
                    profile="standard",
                    overwrite=True,
                )
            self.assertTrue(
                sentinel.is_file(), "Target directory must not be deleted when ci.yml.tmpl absent"
            )

            # Also verify a directory ending in .tmpl aborts with ValueError before --overwrite rmtree
            (fake_tmpl / "AGENTS.md.tmpl").mkdir()
            with (
                mock.patch.multiple(
                    scaffold,
                    REPO_ROOT=fake_root,
                    MANIFEST_PATH=fake_root / "STUDIO_ORG_MANIFEST.json",
                    OVERLAYS_PATH=fake_root / "STARRED_DOMAIN_OVERLAYS.json",
                    TEMPLATE_DIR=fake_tmpl,
                ),
                self.assertRaisesRegex(ValueError, "not a directory"),
            ):
                scaffold.scaffold_project(
                    name="demo-neg",
                    overlay_id="personal-utilities",
                    output_dir=out_dir,
                    profile="standard",
                    overwrite=True,
                )
            self.assertTrue(sentinel.is_file(), "Target directory must not be deleted on .tmpl directory")


if __name__ == "__main__":
    unittest.main()
