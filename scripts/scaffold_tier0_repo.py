#!/usr/bin/env python3
"""Single-command LLM-Native Tier-0 project generator & runtime worker synchronizer."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = REPO_ROOT / "STUDIO_ORG_MANIFEST.json"
OVERLAYS_PATH = REPO_ROOT / "STARRED_DOMAIN_OVERLAYS.json"
TEMPLATE_DIR = REPO_ROOT / "templates" / "tier0-project-scaffold"
CONTROL_PLANE_AGENT_FILES = (
    "code-intel-verifier.md",
    "readonly-gatekeeper.md",
    "tier0-architect.md",
)


def _validate_regular_repo_file(path: Path, root: Path) -> None:
    """Reject '..' traversal, symlinked ancestors/leaf, and non-regular files."""
    rel = path.relative_to(root)
    cur = root
    for part in rel.parts:
        if part == "..":
            raise ValueError(f"Unsafe '..' segment in {rel}")
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing symlink segment {part!r} in {rel}")
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"Not a regular file: {rel}")


def _validate_regular_repo_dir(path: Path, root: Path) -> None:
    """Reject '..' traversal, symlinked ancestors/leaf, root escape, and non-directories."""
    rel = path.relative_to(root)
    cur = root
    for part in rel.parts:
        if part == "..":
            raise ValueError(f"Unsafe '..' segment in {rel}")
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing symlink directory segment {part!r} in {rel}")
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f"Not a directory: {rel}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Directory escapes root: {rel}")


OSI_ALLOWLIST = {
    "MIT",
    "Apache-2.0",
    "BSD-3-Clause",
    "BSD-2-Clause",
    "ISC",
    "MPL-2.0",
    "NCSA",
    "GPL-3.0",
    "AGPL-3.0",
    "LGPL-2.1",
    "LGPL-3.0",
}

EFFORT_TO_OPENCODE_STEPS = {"low": 15, "medium": 25, "high": 30, "xhigh": 40}
HARNESS_PROFILES = ("light", "standard", "advanced")

_LIGHT_AGENTS_TMPL = """# {{PROJECT_NAME}} (`{{OVERLAY_ID}}`)

Lean Tier-Light AAIF SSOT (`{{OVERLAY_TITLE}}`; `CLAUDE.md` -> `@AGENTS.md`, `GEMINI.md` -> `AGENTS.md`).

- **SPDX-OSI Only:** Use OSI-approved dependencies in `UPSTREAM.md` and `upstream-map.toml`.
- **Verify Locally:** Run `just check` (`ruff`, `gitleaks`, `unittest`) and `prek run --all-files`.
"""

_LIGHT_JUSTFILE_TMPL = """# {{PROJECT_NAME}} ({{OVERLAY_ID}}) — Tier-Light Task Runner (`just`)
set shell := ["bash", "-euo", "pipefail", "-c"]

default:
    @just --list

lint:
    ruff check .

gitleaks:
    gitleaks dir --redact .

test:
    python3 -m unittest discover -s tests -v

check: lint gitleaks test
"""

_STANDARD_JUSTFILE_TMPL = """# {{PROJECT_NAME}} ({{OVERLAY_ID}}) — Tier-Standard Task Runner (`just`)
set shell := ["bash", "-euo", "pipefail", "-c"]

default:
    @just --list

lint:
    ruff check .

fmt:
    ruff format src tests

fmt-check:
    ruff format --check src tests

zizmor:
    zizmor --strict-collection --offline .github/workflows/

gitleaks:
    gitleaks dir --redact .

test:
    python3 -m unittest discover -s tests -v

check: lint fmt-check zizmor gitleaks test
"""

_ZERO_SELF_INVENTION_PRECOMMIT_HOOKS = (
    "      # Local prek hooks are best-effort (types:[text] skips binary; types:[executable] is FS mode).\n"
    "      # Authoritative raw-blob `#!` and git-index 100755/120000 run in _tier0-security-gate.yml.\n"
    r"""      - id: no-new-script-files
        name: ban new script files outside tests/
        entry: "Non-test scripts are forbidden outside tests/ (use native upstream configs/CLIs)."
        language: fail
        types: []
        files: '(?i)\.(py|sh|bash|zsh|js|mjs|cjs|ts|rb|pl)$'
        exclude: '^(tests/|scripts/(archive_worktree|bootstrap)_env\.sh$|src/{{PKG_NAME}}/__init__\.py$)'
      - id: no-new-executables
        name: ban new executable files (FS mode, best-effort)
        entry: "Executable files forbidden outside allowlisted scripts/ (use native configs/CLIs)."
        language: fail
        types: [executable]
        exclude: '^scripts/(archive_worktree|bootstrap)_env\.sh$'
      - id: no-new-script-types
        name: ban new script types outside tests/
        entry: "Script-typed files are forbidden outside tests/ (use native upstream configs/CLIs)."
        language: fail
        types_or: [shell, python, ruby, perl, javascript, ts]
        exclude: '^(tests/|scripts/(archive_worktree|bootstrap)_env\.sh$|src/{{PKG_NAME}}/__init__\.py$)'
      - id: no-new-shebangs
        name: ban new text shebang files (best-effort; CI checks raw blobs)
        entry: '\A#!'
        language: pygrep
        args: [--multiline]
        types: [text]
        exclude: '^scripts/(archive_worktree|bootstrap)_env\.sh$'
  - repo: builtin
    hooks:
      - id: check-shebang-scripts-are-executable
"""
)

_LIGHT_PRECOMMIT_TMPL = (
    r"""repos:
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: 3e8a8703264a2f4a69428a0aa4dcb512790b2c8c  # frozen: v6.0.0
    hooks:
      - id: check-merge-conflict
      - id: check-toml
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: 38633d9dcfcefeec97cfd6ca7d3466f08dd696d4  # frozen: v0.17.7
    hooks:
      - id: ruff-check
        files: ^(src|tests|scripts)/
  - repo: https://github.com/gitleaks/gitleaks
    rev: 83d9cd684c87d95d656c1458ef04895a7f1cbd8e  # frozen: v8.30.1
    hooks:
      - id: gitleaks
  - repo: local
    hooks:
      - id: no-tracked-dotenv
        name: no dotenv file other than .env.example is committed
        entry: Dotenv files hold keys and stay out of git.
        language: fail
        files: (^|/)\.env(?!\.example$)
"""
    + _ZERO_SELF_INVENTION_PRECOMMIT_HOOKS
)

_STANDARD_PRECOMMIT_TMPL = (
    r"""repos:
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: 3e8a8703264a2f4a69428a0aa4dcb512790b2c8c  # frozen: v6.0.0
    hooks:
      - id: check-merge-conflict
      - id: check-toml
      - id: check-json
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: 38633d9dcfcefeec97cfd6ca7d3466f08dd696d4  # frozen: v0.17.7
    hooks:
      - id: ruff-check
        files: ^(src|tests|scripts)/
      - id: ruff-format
        args: [--check]
        files: ^(src|tests|scripts)/
  - repo: https://github.com/gitleaks/gitleaks
    rev: 83d9cd684c87d95d656c1458ef04895a7f1cbd8e  # frozen: v8.30.1
    hooks:
      - id: gitleaks
  - repo: https://github.com/zizmorcore/zizmor-pre-commit
    rev: c7d31dc612dffdd4d3b2f2b88b9660d3ab057ee8  # frozen: v1.33.1
    hooks:
      - id: zizmor
        args: [--no-progress, --offline, --strict-collection, --persona=pedantic]
  - repo: local
    hooks:
      - id: no-tracked-dotenv
        name: no dotenv file other than .env.example is committed
        entry: Dotenv files hold keys and stay out of git.
        language: fail
        files: (^|/)\.env(?!\.example$)
"""
    + _ZERO_SELF_INVENTION_PRECOMMIT_HOOKS
)

_LIGHT_SMOKE_TEST_TMPL = '''"""Smoke tests verifying Tier-Light LLM-Native scaffold invariants."""

from __future__ import annotations

import pathlib
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestTier0LightSmoke(unittest.TestCase):
    """Validate lean Tier-Light AAIF files and zero banned harness artifacts."""

    def test_aaif_and_upstream_pointers(self) -> None:
        agents = ROOT / "AGENTS.md"
        self.assertTrue(agents.is_file())
        self.assertLessEqual(agents.stat().st_size, 2000)
        claude = ROOT / "CLAUDE.md"
        self.assertTrue(claude.read_text(encoding="utf-8").lstrip().startswith("@AGENTS.md"))
        self.assertTrue((ROOT / "GEMINI.md").exists())
        self.assertTrue((ROOT / "UPSTREAM.md").is_file())
        tomllib.loads((ROOT / "upstream-map.toml").read_text(encoding="utf-8"))

    def test_zero_banned_or_heavy_boilerplate(self) -> None:
        for rel in (
            ".codex/hooks.json",
            ".claude/CLAUDE.md",
            ".claude/rules",
            ".omp",
            ".omp/mcp.json",
            ".omc",
            ".mcp.json",
            "opencode.json",
            "orca.yaml",
        ):
            self.assertFalse((ROOT / rel).exists(), f"Unexpected artifact in Tier-Light: {rel}")


if __name__ == "__main__":
    unittest.main()
'''

_STANDARD_SMOKE_TEST_TMPL = '''"""Smoke tests verifying Tier-Standard LLM-Native scaffold invariants."""

from __future__ import annotations

import json
import pathlib
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestTier0StandardSmoke(unittest.TestCase):
    """Validate Tier-Standard AAIF files, manifests, and zero heavy boilerplate."""

    def test_aaif_and_manifests(self) -> None:
        agents = ROOT / "AGENTS.md"
        self.assertTrue(agents.is_file())
        agents_text = agents.read_text(encoding="utf-8")
        self.assertLessEqual(len(agents_text.splitlines()), 45)
        self.assertLessEqual(len(agents_text), 1600)
        self.assertNotIn("<!--", agents_text)
        self.assertTrue((ROOT / "CLAUDE.md").read_text(encoding="utf-8").lstrip().startswith("@AGENTS.md"))
        self.assertTrue((ROOT / "GEMINI.md").exists())
        self.assertTrue((ROOT / "UPSTREAM.md").is_file())
        self.assertTrue((ROOT / "docs" / "adr" / "CATALOG.md").is_file())
        self.assertTrue((ROOT / ".github" / "workflows" / "ci.yml").is_file())
        tomllib.loads((ROOT / "upstream-map.toml").read_text(encoding="utf-8"))
        tomllib.loads((ROOT / "mise.toml").read_text(encoding="utf-8"))
        json.loads((ROOT / "UPSTREAM_SKILLS_LOCK.json").read_text(encoding="utf-8"))

    def test_zero_banned_or_advanced_only_boilerplate(self) -> None:
        for rel in (
            ".codex/hooks.json",
            ".claude/CLAUDE.md",
            ".claude/rules",
            ".omp",
            ".omp/mcp.json",
            ".omc",
            ".mcp.json",
            "opencode.json",
            "orca.yaml",
        ):
            self.assertFalse((ROOT / rel).exists(), f"Unexpected artifact in Tier-Standard: {rel}")


if __name__ == "__main__":
    unittest.main()
'''


def load_json(path: Path) -> dict[str, Any]:
    """Load a UTF-8 JSON file into a dictionary."""
    return json.loads(path.read_text(encoding="utf-8"))


def parse_agent_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    """Parse minimal YAML frontmatter from a canonical .claude/agents/*.md file."""
    lines = raw.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        raise ValueError("Canonical agent file must start with YAML frontmatter '---'")
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise ValueError("Unterminated YAML frontmatter in agent file")

    meta: dict[str, Any] = {}
    for line in lines[1:end_idx]:
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip()
        v = val.strip()
        if v.startswith("[") and v.endswith("]"):
            inner = v[1:-1].strip()
            meta[k] = [item.strip() for item in inner.split(",") if item.strip()] if inner else []
        elif v.isdigit():
            meta[k] = int(v)
        else:
            meta[k] = v
    body = "\n".join(lines[end_idx + 1 :]).strip()
    return meta, body


def _codex_toml_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def sync_runtime_workers_and_mcp(target_dir: Path, manifest: dict[str, Any]) -> list[str]:
    """Generate 3-runtime worker parity & 6/6 stdio MCP configs from .claude/agents/*.md."""
    claude_agents_dir = target_dir / ".claude" / "agents"
    if not claude_agents_dir.is_dir() or claude_agents_dir.is_symlink():
        raise FileNotFoundError(f"Missing non-symlink .claude/agents directory in {target_dir}")
    for ancestor in (target_dir / ".claude", claude_agents_dir):
        if ancestor.is_symlink():
            raise ValueError(f"Refusing symlink directory: {ancestor}")

    agent_files = sorted(claude_agents_dir.glob("*.md"))
    if not agent_files:
        raise ValueError(f"No canonical agent markdown files found in {claude_agents_dir}")
    for agent_path in agent_files:
        _validate_regular_repo_file(agent_path, target_dir)

    codex_agents_dir = target_dir / ".codex" / "agents"
    codex_agents_dir.mkdir(parents=True, exist_ok=True)
    retired_omp_dir = target_dir / ".omp"
    if retired_omp_dir.exists():
        shutil.rmtree(retired_omp_dir)

    canonical_servers: dict[str, Any] = manifest["tier0_foundation_rule"]["mcp_parity"]["canonical_servers"]
    opencode_agents: dict[str, Any] = {}
    synced_roles: list[str] = []

    for agent_path in agent_files:
        meta, body = parse_agent_frontmatter(agent_path.read_text(encoding="utf-8"))
        role = str(meta.get("name") or agent_path.stem)
        desc = str(meta.get("description") or f"Tier-0 {role} worker")
        effort = str(meta.get("effort") or "high")
        max_turns = int(meta.get("maxTurns") or EFFORT_TO_OPENCODE_STEPS.get(effort, 30))
        tools_raw = str(meta.get("tools") or "Read, Grep, Glob")
        synced_roles.append(role)

        # 1. Codex agent TOML
        codex_hdr = (
            f"# Generated from .claude/agents/{agent_path.name} by scaffold_tier0_repo.py --sync-workers."
        )
        codex_toml = "\n".join(
            [
                codex_hdr,
                f'name = "{_codex_toml_escape(role)}"',
                f'description = "{_codex_toml_escape(desc)}"',
                'model = "gpt-6.3-astra"',
                f'model_reasoning_effort = "{effort}"',
                'developer_instructions = """',
                "Follow canonical AGENTS.md.",
                body,
                '"""',
                "",
            ]
        )
        (codex_agents_dir / f"{role}.toml").write_text(codex_toml, encoding="utf-8")

        # 2. OpenCode V2 agent entry
        is_readonly = "Bash" not in {t.strip() for t in tools_raw.split(",")}
        perms = (
            [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "read", "resource": "*", "effect": "allow"},
                {"action": "glob", "resource": "*", "effect": "allow"},
                {"action": "grep", "resource": "*", "effect": "allow"},
                {"action": "read", "resource": "*.env", "effect": "deny"},
                {"action": "read", "resource": "*.env.*", "effect": "deny"},
            ]
            if is_readonly
            else [
                {"action": "subagent", "resource": "*", "effect": "deny"},
                {"action": "read", "resource": "*.env", "effect": "deny"},
                {"action": "read", "resource": "*.env.*", "effect": "deny"},
            ]
        )
        opencode_agents[role] = {
            "description": desc,
            "mode": "subagent",
            "steps": max_turns,
            "system": f"Follow canonical AGENTS.md.\n{body}",
            "permissions": perms,
        }

    # 6/6 stdio MCP parity configs (zero .omp/mcp.json)
    _write_mcp_configs(target_dir, canonical_servers, opencode_agents)
    return synced_roles


def _write_mcp_configs(
    target_dir: Path,
    canonical_servers: dict[str, Any],
    opencode_agents: dict[str, Any],
) -> None:
    """Write all 6 stdio MCP configs cleanly with zero global leaks."""
    # 1. .mcp.json & 6. .pi/mcp.json
    mcp_payload = {"mcpServers": canonical_servers}
    (target_dir / ".mcp.json").write_text(json.dumps(mcp_payload, indent=2) + "\n", encoding="utf-8")
    (target_dir / ".pi").mkdir(parents=True, exist_ok=True)
    (target_dir / ".pi" / "mcp.json").write_text(json.dumps(mcp_payload, indent=2) + "\n", encoding="utf-8")

    # 2. .claude/settings.json
    claude_dir = target_dir / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    claude_settings = {
        "model": "claude-opus-5-6",
        "fastMode": False,
        "effortLevel": "high",
        "fallbackModel": ["claude-sonnet-5-6"],
        "availableModels": ["claude-opus-5-6", "claude-sonnet-5-6"],
        "enabledMcpjsonServers": list(canonical_servers.keys()),
        "env": {
            "CLAUDE_CODE_SUBAGENT_MODEL": "claude-opus-5-6",
            "CLAUDE_CODE_WORKFLOW_SUBAGENT_MODEL": "claude-opus-5-6",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-sonnet-5-6",
            "XERJ_URL": "http://127.0.0.1:9200",
            "XERJ_DISABLE_FEEDBACK": "true",
        },
        "mcpServers": canonical_servers,
        "permissions": {
            "deny": [
                "Edit(~/Documents/upstream/**)",
                "Read(~/Documents/upstream/**)",
                "Read(.env)",
                "Read(.env.*)",
                "Read(.env*)",
                "Read(**/.env)",
                "Read(**/.env.*)",
                "Read(**/.env*)",
                "Read(//**/.env)",
                "Read(//**/.env.*)",
                "Read(//**/.env*)",
                "Read(**/age.txt)",
                "Read(//**/age.txt)",
                "Read(**/live-age.txt)",
                "Read(//**/live-age.txt)",
                "Read(~/.ssh/id_*)",
                "Edit(.env)",
                "Edit(.env.*)",
                "Edit(.env*)",
                "Edit(**/.env)",
                "Edit(**/.env.*)",
                "Edit(**/.env*)",
                "Edit(//**/.env)",
                "Edit(//**/.env.*)",
                "Edit(//**/.env*)",
                "Edit(**/age.txt)",
                "Edit(//**/age.txt)",
                "Edit(**/live-age.txt)",
                "Edit(//**/live-age.txt)",
                "Edit(~/.ssh/id_*)",
                "Bash(*git*push*--force*)",
                "Bash(*git*push* -f*)",
                "Bash(*--no-verify*)",
                "Bash(*:9223*)",
            ]
        },
    }
    (claude_dir / "settings.json").write_text(json.dumps(claude_settings, indent=2) + "\n", encoding="utf-8")

    # 3. .codex/config.toml
    codex_dir = target_dir / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    codex_lines = [
        "# Project-level OpenAI Codex CLI configuration",
        'model = "gpt-6.3-astra"',
        'model_reasoning_effort = "high"',
        'service_tier = "default"',
        'sandbox_mode = "workspace-write"',
        "",
        "[features]",
        "fast_mode = false",
        "multi_agent_v2 = true",
        "memories = true",
        "",
    ]
    for srv_name, srv_cfg in canonical_servers.items():
        args_toml = ", ".join(f'"{a}"' for a in srv_cfg.get("args", []))
        codex_lines.extend(
            [
                f"[mcp_servers.{srv_name}]",
                f'command = "{srv_cfg["command"]}"',
                f"args = [{args_toml}]",
                "",
            ]
        )
        if srv_cfg.get("env"):
            codex_lines.append(f"[mcp_servers.{srv_name}.env]")
            for ek, ev in srv_cfg["env"].items():
                codex_lines.append(f'{ek} = "{ev}"')
            codex_lines.append("")
    (codex_dir / "config.toml").write_text("\n".join(codex_lines), encoding="utf-8")

    # 4. .gemini/settings.json
    gemini_dir = target_dir / ".gemini"
    gemini_dir.mkdir(parents=True, exist_ok=True)
    gemini_servers = {
        name: {k: v for k, v in cfg.items() if k != "type"} for name, cfg in canonical_servers.items()
    }
    gemini_settings = {
        "context": {"fileName": ["AGENTS.md", "GEMINI.md"]},
        "mcpServers": gemini_servers,
    }
    (gemini_dir / "settings.json").write_text(json.dumps(gemini_settings, indent=2) + "\n", encoding="utf-8")

    # 5. opencode.json (OpenCode V2 schema)
    oc_servers = {}
    for srv_name, srv_cfg in canonical_servers.items():
        entry: dict[str, Any] = {
            "type": "local",
            "command": [srv_cfg["command"], *srv_cfg.get("args", [])],
            "disabled": False,
        }
        if srv_cfg.get("env"):
            entry["environment"] = srv_cfg["env"]
        oc_servers[srv_name] = entry

    opencode_payload = {
        "$schema": "https://opencode.ai/config.json",
        "plugins": [],
        "agents": opencode_agents,
        "mcp": {"servers": oc_servers},
        "permissions": [
            {"action": "*", "resource": "*", "effect": "allow"},
            {"action": "*", "resource": ".env", "effect": "deny"},
            {"action": "*", "resource": ".env.*", "effect": "deny"},
            {"action": "*", "resource": "**/.env", "effect": "deny"},
            {"action": "*", "resource": "**/.env.*", "effect": "deny"},
            {"action": "*", "resource": "**/Documents/upstream/**", "effect": "deny"},
        ],
    }
    (target_dir / "opencode.json").write_text(json.dumps(opencode_payload, indent=2) + "\n", encoding="utf-8")


def _slug_to_ident(slug: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", slug.replace("-", "_")).lower()


def _render_template(raw: str, replacements: dict[str, str]) -> str:
    out = raw
    for key, value in replacements.items():
        out = out.replace(f"{{{{{key}}}}}", value)
    return out


def scaffold_project(
    name: str,
    overlay_id: str,
    output_dir: Path,
    org_slug: str = "noesis-atelier",
    overwrite: bool = False,
    git_init: bool = False,
    profile: str = "advanced",
) -> Path:
    """Generate a Tier-0 compliant project repository for the selected overlay and profile."""
    if profile not in HARNESS_PROFILES:
        raise ValueError(f"Unknown profile '{profile}'. Valid profiles: {', '.join(HARNESS_PROFILES)}")

    output_dir = output_dir.resolve()
    _validate_regular_repo_file(MANIFEST_PATH, REPO_ROOT)
    _validate_regular_repo_file(OVERLAYS_PATH, REPO_ROOT)
    manifest = load_json(MANIFEST_PATH)
    overlays = load_json(OVERLAYS_PATH)
    if overlay_id not in overlays["overlays"]:
        valid = ", ".join(sorted(overlays["overlays"].keys()))
        raise ValueError(f"Unknown overlay '{overlay_id}'. Valid overlays: {valid}")

    # Pre-validate all source directories & files before any destructive --overwrite removal
    light_skip = {
        ".github/workflows/ci.yml",
        "UPSTREAM_SKILLS_LOCK.json",
        "docs/adr/CATALOG.md",
        "mise.toml",
        "orca.yaml",
    }
    standard_skip = {"orca.yaml"}
    profile_overrides: dict[str, dict[str, str]] = {
        "light": {
            "AGENTS.md": _LIGHT_AGENTS_TMPL,
            "justfile": _LIGHT_JUSTFILE_TMPL,
            ".pre-commit-config.yaml": _LIGHT_PRECOMMIT_TMPL,
            "tests/test_foundation_smoke.py": _LIGHT_SMOKE_TEST_TMPL,
        },
        "standard": {
            "justfile": _STANDARD_JUSTFILE_TMPL,
            ".pre-commit-config.yaml": _STANDARD_PRECOMMIT_TMPL,
            "tests/test_foundation_smoke.py": _STANDARD_SMOKE_TEST_TMPL,
        },
        "advanced": {},
    }
    skip_set = light_skip if profile == "light" else (standard_skip if profile == "standard" else set())
    overrides = profile_overrides[profile]
    shared_files = [".gitleaks.toml"]
    if profile in ("standard", "advanced"):
        shared_files = ["sgconfig.yml", "rules/zero_self_invention.yml", ".gitleaks.toml"]

    def _raise_walk_error(err: OSError) -> None:
        raise err

    _validate_regular_repo_dir(TEMPLATE_DIR, REPO_ROOT)
    discovered_tmpls: list[Path] = []
    for dirpath_str, dirnames, filenames in os.walk(
        TEMPLATE_DIR, topdown=True, followlinks=False, onerror=_raise_walk_error
    ):
        dirpath = Path(dirpath_str)
        dirnames.sort()
        filenames.sort()
        for dname in dirnames:
            dpath = dirpath / dname
            _validate_regular_repo_dir(dpath, TEMPLATE_DIR)
            if dname.endswith(".tmpl"):
                raise ValueError(f"Template path must be a regular file, not a directory: {dpath}")
        for fname in filenames:
            if fname.endswith(".tmpl"):
                fpath = dirpath / fname
                _validate_regular_repo_file(fpath, TEMPLATE_DIR)
                discovered_tmpls.append(fpath)

    discovered_rel_strs = {p.relative_to(TEMPLATE_DIR).as_posix() for p in discovered_tmpls}
    if profile in ("standard", "advanced") and ".github/workflows/ci.yml.tmpl" not in discovered_rel_strs:
        raise FileNotFoundError(
            f"Missing required template '.github/workflows/ci.yml.tmpl' in {TEMPLATE_DIR}"
        )

    tmpl_entries: list[tuple[str, str]] = []
    for tmpl_path in sorted(discovered_tmpls):
        rel_str = tmpl_path.relative_to(TEMPLATE_DIR).as_posix()[:-5]  # strip .tmpl
        if rel_str in skip_set:
            continue
        raw_tmpl = overrides[rel_str] if rel_str in overrides else tmpl_path.read_text(encoding="utf-8")
        tmpl_entries.append((rel_str, raw_tmpl))

    shared_sources: list[tuple[str, Path]] = []
    for shared_rel in shared_files:
        src = REPO_ROOT / shared_rel
        _validate_regular_repo_file(src, REPO_ROOT)
        shared_sources.append((shared_rel, src))

    agent_sources: list[tuple[str, Path]] = []
    if profile == "advanced":
        for agent_name in CONTROL_PLANE_AGENT_FILES:
            agent_src = REPO_ROOT / ".claude" / "agents" / agent_name
            _validate_regular_repo_file(agent_src, REPO_ROOT)
            agent_sources.append((agent_name, agent_src))

    if output_dir.exists() and any(output_dir.iterdir()):
        if not overwrite:
            raise FileExistsError(f"Target directory already exists and is non-empty: {output_dir}")
        shutil.rmtree(output_dir)

    overlay = overlays["overlays"][overlay_id]
    winners = overlay["winners"]
    python_ver = overlay["runtime_profile"]["python_version"]
    mcp_servers = overlay["runtime_profile"]["mcp_servers"]
    orca_ver = manifest["tier0_foundation_rule"]["orca_version_pin"]
    today = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    now_utc = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    table_rows = "\n".join(
        (
            f"| `{w['repo']}` | `{w['spdx']}` | {w['url']} | "
            f"{w['language']} | {w['stars']:,} | {w['role']} | {w['origin']} |"
        )
        for w in winners
    )
    map_entries = "\n".join(
        (
            f"{_slug_to_ident(w['repo'].split('/')[-1])} = "
            f'{{ repo = "{w["url"]}", spdx = "{w["spdx"]}", stars = {w["stars"]} }}'
        )
        for w in winners
    )

    pkg_name = _slug_to_ident(name)
    replacements = {
        "PROJECT_NAME": name,
        "PKG_NAME": pkg_name,
        "OVERLAY_ID": overlay_id,
        "OVERLAY_TITLE": overlay["title"],
        "PYTHON_VERSION": python_ver,
        "ORG_SLUG": org_slug,
        "ORCA_VERSION": orca_ver,
        "MCP_LIST": ", ".join(mcp_servers),
        "UPSTREAM_TABLE_ROWS": table_rows,
        "UPSTREAM_MAP_ENTRIES": map_entries,
        "GENERATED_DATE": today,
        "GENERATED_AT_UTC": now_utc,
    }

    output_dir.mkdir(parents=True, exist_ok=True)

    # Render pre-validated templates/tier0-project-scaffold/**/*.tmpl (profile-filtered)
    for rel_str, raw_tmpl in tmpl_entries:
        dest = (
            output_dir / "src" / pkg_name / "__init__.py"
            if rel_str == "src/__init__.py"
            else output_dir / rel_str
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        rendered = _render_template(raw_tmpl, replacements)
        dest.write_text(rendered, encoding="utf-8")
        if dest.suffix == ".sh":
            os.chmod(dest, 0o755)

    # Copy pre-validated shared Tier-0 policy files & worker configs
    for shared_rel, src in shared_sources:
        dst = output_dir / shared_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst, follow_symlinks=False)

    # Symlink GEMINI.md -> AGENTS.md
    gemini_link = output_dir / "GEMINI.md"
    if not gemini_link.exists():
        gemini_link.symlink_to("AGENTS.md")

    if profile == "advanced":
        claude_agents_dst = output_dir / ".claude" / "agents"
        claude_agents_dst.mkdir(parents=True, exist_ok=True)
        for agent_name, agent_src in agent_sources:
            shutil.copyfile(agent_src, claude_agents_dst / agent_name, follow_symlinks=False)
        sync_runtime_workers_and_mcp(output_dir, manifest)

    if git_init:
        subprocess.run(["git", "-C", str(output_dir), "init", "-b", "main"], check=True, capture_output=True)

    return output_dir


def validate_manifest_and_repo(
    repo_dir: Path,
    profile: str = "advanced",
    is_tier2_private: bool | None = None,
) -> None:
    """Validate STUDIO_ORG_MANIFEST.json, STARRED_DOMAIN_OVERLAYS.json, and repo invariants."""
    if profile not in HARNESS_PROFILES:
        raise ValueError(f"Unknown profile '{profile}'. Valid profiles: {', '.join(HARNESS_PROFILES)}")

    _validate_regular_repo_file(MANIFEST_PATH, REPO_ROOT)
    _validate_regular_repo_file(OVERLAYS_PATH, REPO_ROOT)
    manifest = load_json(MANIFEST_PATH)
    overlays = load_json(OVERLAYS_PATH)

    assert manifest["architecture_model"]["adr"] == "ADR-0001"
    assert manifest["two_ecosystem_boundary"]["adr"] == "ADR-0002"
    assert set(manifest["harness_profiles"]["profiles"].keys()) == set(HARNESS_PROFILES)
    expected_overlays = set(manifest["architecture_model"]["tier_2_private_domain_vault"]["domain_overlays"])
    assert expected_overlays == set(overlays["overlays"].keys())
    assert overlays["audit_summary"]["total_starred"] == 644

    for oid, ov in overlays["overlays"].items():
        assert ov["winner_count"] > 0, f"Overlay {oid} has no winners"
        for winner in ov["winners"]:
            assert winner["spdx"] in OSI_ALLOWLIST, f"Non-OSI winner {winner['repo']}: {winner['spdx']}"

    t0_rule = manifest["tier0_foundation_rule"]
    agents_md = repo_dir / "AGENTS.md"
    assert not agents_md.is_symlink(), "AGENTS.md must be a regular file, not a symlink"
    assert agents_md.is_file(), "Missing AGENTS.md"
    assert agents_md.resolve().is_relative_to(repo_dir.resolve()), "AGENTS.md escapes repository root"
    agents_text = agents_md.read_text(encoding="utf-8")
    assert agents_md.stat().st_size <= t0_rule["agents_md_max_bytes"], (
        f"AGENTS.md exceeds {t0_rule['agents_md_max_bytes']}B guard"
    )
    max_lines = t0_rule.get("agents_md_max_lines", 45)
    max_chars = t0_rule.get("agents_md_max_chars", 1600)
    assert len(agents_text.splitlines()) <= max_lines, (
        f"AGENTS.md exceeds {max_lines}L strict budget: {len(agents_text.splitlines())}"
    )
    assert len(agents_text) <= max_chars, f"AGENTS.md exceeds {max_chars}c strict budget: {len(agents_text)}"
    if t0_rule.get("agents_md_forbid_html_comments", True):
        assert "<!--" not in agents_text, "AGENTS.md contains forbidden HTML comment (<!--)"
    claude_md = repo_dir / "CLAUDE.md"
    _validate_regular_repo_file(claude_md, repo_dir)
    assert claude_md.read_text(encoding="utf-8").lstrip().startswith("@AGENTS.md")
    assert (repo_dir / "GEMINI.md").exists()
    assert (repo_dir / "UPSTREAM.md").is_file()
    assert (repo_dir / "upstream-map.toml").is_file()
    assert (repo_dir / "justfile").is_file()
    assert (repo_dir / ".pre-commit-config.yaml").is_file() or (repo_dir / "prek.toml").is_file(), (
        "Missing .pre-commit-config.yaml or prek.toml"
    )
    assert (repo_dir / ".gitleaks.toml").is_file()

    for banned_rel in t0_rule["banned_in_repo_artifacts"]:
        assert not (repo_dir / banned_rel).exists(), f"Banned repo artifact found: {banned_rel}"

    if profile in ("light", "standard"):
        for heavy_rel in (".mcp.json", "opencode.json", "orca.yaml", ".claude/agents", ".codex/agents"):
            assert not (repo_dir / heavy_rel).exists(), (
                f"Heavy boilerplate unexpected in {profile}: {heavy_rel}"
            )

    tier2_names = {
        repo.split("/")[-1]
        for repo in manifest["architecture_model"]["tier_2_private_domain_vault"]["repositories"]
    }
    is_tier2 = (repo_dir.name in tier2_names) if is_tier2_private is None else is_tier2_private

    if profile in ("standard", "advanced"):
        assert (repo_dir / "mise.toml").is_file()
        assert (repo_dir / "UPSTREAM_SKILLS_LOCK.json").is_file()
        assert (repo_dir / "docs" / "adr" / "CATALOG.md").is_file()
        if not is_tier2:
            wf_dir = repo_dir / ".github" / "workflows"
            assert any(
                (wf_dir / name).is_file() for name in ("ci.yml", "tier0-ci.yml", "convergence-ci.yml")
            ), "Non-Tier-2 repo missing CI workflow (ci.yml, tier0-ci.yml, or convergence-ci.yml)"

    if profile == "advanced":
        for mcp_cfg in manifest["tier0_foundation_rule"]["mcp_parity"]["configs"]:
            mcp_path = repo_dir / mcp_cfg
            _validate_regular_repo_file(mcp_path, repo_dir)
        codex_cfg = repo_dir / ".codex" / "config.toml"
        opencode_cfg = repo_dir / "opencode.json"
        _validate_regular_repo_file(codex_cfg, repo_dir)
        _validate_regular_repo_file(opencode_cfg, repo_dir)
        codex_toml = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
        opencode_raw = opencode_cfg.read_text(encoding="utf-8")
        for retired in ("oh-my-pi", "qmd", "dsh"):
            assert retired not in opencode_raw.lower(), f"Retired {retired} provider found in opencode.json"
        opencode_json = json.loads(opencode_raw)
        expected_servers = set(manifest["tier0_foundation_rule"]["mcp_parity"]["canonical_servers"].keys())
        assert set(codex_toml.get("mcp_servers", {}).keys()) == expected_servers
        assert set(opencode_json.get("mcp", {}).get("servers", {}).keys()) == expected_servers

        claude_agents_dir = repo_dir / ".claude" / "agents"
        codex_agents_dir = repo_dir / ".codex" / "agents"
        _validate_regular_repo_dir(claude_agents_dir, repo_dir)
        _validate_regular_repo_dir(codex_agents_dir, repo_dir)
        claude_agent_paths = sorted(claude_agents_dir.glob("*.md"))
        codex_agent_paths = sorted(codex_agents_dir.glob("*.toml"))
        for p in claude_agent_paths:
            _validate_regular_repo_file(p, repo_dir)
        for p in codex_agent_paths:
            _validate_regular_repo_file(p, repo_dir)
        claude_roles = {p.stem for p in claude_agent_paths}
        codex_roles = {p.stem for p in codex_agent_paths}
        oc_roles = set(opencode_json.get("agents", {}).keys())
        assert claude_roles == codex_roles == oc_roles


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for Tier-0 repo scaffolding, worker sync, and manifest validation."""
    parser = argparse.ArgumentParser(description="Studio Org Tier-0 LLM-Native Project Scaffold & Validator")
    parser.add_argument("--name", help="New repository name to scaffold")
    parser.add_argument(
        "--overlay",
        choices=[
            "illustration-learning",
            "touchdesigner-creative-av",
            "compounding-research",
            "personal-utilities",
        ],
        help="SPDX-OSI domain overlay for the scaffolded repository",
    )
    parser.add_argument("--output", type=Path, help="Output directory for scaffolded repository")
    parser.add_argument("--org-slug", default="noesis-atelier", help="Target GitHub organization slug")
    parser.add_argument(
        "--profile",
        choices=list(HARNESS_PROFILES),
        default="advanced",
        help="Proportional Tier-0 harness profile (light, standard, or advanced; default: advanced)",
    )
    parser.add_argument("--overwrite", action="store_true", help="Replace non-empty output directory")
    parser.add_argument("--git-init", action="store_true", help="Initialize git repository on main")
    parser.add_argument(
        "--sync-workers", type=Path, help="Regenerate 4-runtime workers & 6/6 MCP configs in target dir"
    )
    parser.add_argument(
        "--validate-manifest", action="store_true", help="Validate org manifest, overlays, and control plane"
    )
    args = parser.parse_args(argv)

    if args.sync_workers:
        _validate_regular_repo_file(MANIFEST_PATH, REPO_ROOT)
        manifest = load_json(MANIFEST_PATH)
        roles = sync_runtime_workers_and_mcp(args.sync_workers.resolve(), manifest)
        print(f"SYNC_WORKERS_OK roles={len(roles)} ({', '.join(roles)})")
        return 0

    if args.validate_manifest:
        validate_manifest_and_repo(REPO_ROOT)
        print("VALIDATE_MANIFEST_OK=1")
        return 0

    if args.name and args.overlay and args.output:
        out = scaffold_project(
            name=args.name,
            overlay_id=args.overlay,
            output_dir=args.output.resolve(),
            org_slug=args.org_slug,
            overwrite=args.overwrite,
            git_init=args.git_init,
            profile=args.profile,
        )
        print(f"SCAFFOLD_OK path={out} overlay={args.overlay} profile={args.profile}")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
