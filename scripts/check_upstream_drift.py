#!/usr/bin/env python3
"""Offline parity & online upstream drift auditor for noesis-atelier/.github.

Pure Python 3.13 stdlib (zero third-party imports, zero shell=True, zero trading/broker symbols).
Verifies 1:1 parity across:
  - STUDIO_ORG_MANIFEST.json["pinned_toolchain"] <-> upstream-map.toml [toolchain]
  - mise.toml [tools] exact pins <-> pinned_toolchain (floating prefixes rejected, ADR-0003)
  - pyproject.toml [dependency-groups].dev <-> pinned_toolchain
  - .pre-commit-config.yaml frozen versions <-> pinned_toolchain; every pre-commit rev in the control plane,
    scaffold template, and scaffold generator is a 40-char SHA with a frozen tag and identical per repo
  - UPSTREAM.md tool pins & 40-char workflow SHAs <-> .github/workflows/*.yml & templates
  - STARRED_DOMAIN_OVERLAYS.json SPDX allowlist <-> scaffold_tier0_repo.OSI_ALLOWLIST

Optionally queries live GitHub Releases/Tags and PyPI JSON API (--online). Online mode is a fail-closed
receipt (ADR-0003): every target must resolve to its reviewed, canonical, non-archived upstream (complete REST
metadata) whose reviewed tag still exists (anonymous `git ls-remote`). Evidence is kept per class: pinned Git
objects (tag peels to the reviewed 40-char SHA), observed version tags (version-only pins; existence only),
and PyPI package artifacts (exact pinned release with usable sha256-digested files, plus PyPI publisher
attestations where provenance is claimed). Any lookup failure, incomplete evidence or identity failure
exits 3.

Every invocation with --json-out publishes exactly one report for that invocation: it is bound to the
checked-out commit, its input inventory, the checker digest and the run/attempt, validated, staged under
a unique name and atomically promoted. A report that cannot be attributed or validated is never
published (exit 4).
"""

from __future__ import annotations

import argparse
import base64
import binascii
import datetime as dt
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

UPSTREAM_ROW_RE = re.compile(
    r"^\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|\s*(https://github\.com/[^\s|]+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$"
)
USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([^'\"\s#]+)['\"]?(?:\s*#\s*(.+?))?\s*$")
SHA40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
PRERELEASE_RE = re.compile(r"(?:-rc|-alpha|-beta|\d+(?:a|b)\d+)", re.IGNORECASE)
PRECOMMIT_REV_RE = re.compile(
    r"^\s*-\s*repo:\s*https://github\.com/([^\s]+)\s*$\n\s*rev:\s*[0-9a-f]{40}\s*#\s*frozen:\s*v?([^\s]+)",
    re.MULTILINE,
)
PRECOMMIT_PIN_RE = re.compile(
    r"^\s*-\s*repo:\s*https://github\.com/(\S+?)/?\s*$\n\s*rev:\s*(\S+)(?:[ \t]*#[ \t]*frozen:[ \t]*(\S+))?",
    re.MULTILINE,
)
PRECOMMIT_PIN_SOURCES = (
    ".pre-commit-config.yaml",
    "templates/tier0-project-scaffold/.pre-commit-config.yaml.tmpl",
    "scripts/scaffold_tier0_repo.py",
)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
UTC_STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
INTEGRITY_FAILURE_STATUSES = frozenset(
    {"lookup-failed", "unresolved", "archived", "non-canonical", "pin-withdrawn", "identity-mismatch"}
)
ITEM_STATUSES = INTEGRITY_FAILURE_STATUSES | {"current", "drift-available"}
GIT_OBJECT_EVIDENCE = frozenset({"matched", "mismatched", "not-claimed", "unresolved"})
VERSION_TAG_EVIDENCE = frozenset({"observed", "absent", "unresolved"})
PACKAGE_EVIDENCE = frozenset(
    {
        "not-claimed",
        "published",
        "provenance-verified",
        "withdrawn",
        "unavailable",
        "unresolved",
        "mismatched",
    }
)
PACKAGE_VERIFIED = frozenset({"published", "provenance-verified"})

REPORT_SCHEMA = "studio.upstream-drift.v3"
OUTCOME_EXIT_CODES = {
    "pass": 0,
    "parity-only": 0,
    "parity-failed": 1,
    "drift-gated": 2,
    "integrity-failed": 3,
}
EXIT_UNPUBLISHABLE = 4
CHECKER_REL = "scripts/check_upstream_drift.py"
REQUIRED_PARITY_FILES = (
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
)

# Reviewed publisher/repository of every consumed toolchain component. This binding is independent of the
# URLs under examination: upstream-map.toml and the UPSTREAM.md register must both agree with it.
REVIEWED_TOOL_SOURCES: dict[str, str] = {
    "uv": "astral-sh/uv",
    "mise": "jdx/mise",
    "ruff": "astral-sh/ruff",
    "ast_grep": "ast-grep/ast-grep",
    "gitleaks": "gitleaks/gitleaks",
    "zizmor": "zizmorcore/zizmor",
    "trivy": "aquasecurity/trivy",
    "prek": "j178/prek",
    "orca": "stablyai/orca",
    "codebase_memory_mcp": "DeusData/codebase-memory-mcp",
    "xerj": "xerj-org/xerj",
}


class UpstreamNotFound(LookupError):
    """The upstream API answered 404 for this path (definitive absence)."""


class UpstreamLookupError(RuntimeError):
    """The upstream API could not be reached or answered with a non-404 failure."""


class UnpublishableReport(RuntimeError):
    """The report cannot be attributed to this invocation or failed validation; nothing is published."""


# Reviewed publisher/repository of every consumed external pre-commit hook id. Each hook stanza in the control
# plane, scaffold template and scaffold generator must name exactly this repository for every hook id it runs;
# agreement between those sources alone does not establish who publishes the hook.
REVIEWED_HOOK_SOURCES: dict[str, str] = {
    "check-merge-conflict": "pre-commit/pre-commit-hooks",
    "check-toml": "pre-commit/pre-commit-hooks",
    "check-json": "pre-commit/pre-commit-hooks",
    "ruff-check": "astral-sh/ruff-pre-commit",
    "ruff-format": "astral-sh/ruff-pre-commit",
    "gitleaks": "gitleaks/gitleaks",
    "zizmor": "zizmorcore/zizmor-pre-commit",
}
# PyPA packaging 26.3 `_build_tag_regex`, applied with `.match`: ASCII leading digits, then any remainder.
WHEEL_BUILD_TAG_RE = re.compile(r"(\d+)(.*)", re.ASCII)
HOOK_REPO_LINE_RE = re.compile(r"^(\s*)-\s*repo:\s*(\S+)\s*$")
HOOK_ID_LINE_RE = re.compile(r"^\s*-\s*id:\s*(\S+)\s*$")

# Tool -> (PyPI package, provenance claimed). Package evidence always means the exact pinned release has
# usable (non-yanked) files with sha256 digests. Provenance is claimed only where PyPI serves publisher
# attestations for the pinned release (prek: GitHub j178/prek release.yml); every usable file must then be
# attested by the reviewed repository with a subject digest equal to PyPI's sha256. These are PyPI-verified
# PEP 740 attestations; their Sigstore signatures are not re-verified here.
PYPI_PACKAGES: dict[str, tuple[str, bool]] = {
    "ruff": ("ruff", False),
    "ast_grep": ("ast-grep-cli", False),
    "prek": ("prek", True),
    "zizmor": ("zizmor", False),
    "codebase_memory_mcp": ("codebase-memory-mcp", False),
}

EXPECTED_OSI_ALLOWLIST = {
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


def _norm_key(key: str) -> str:
    return key.strip().replace("-", "_").lower()


def _https_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 15.0) -> Any:
    if not url.startswith("https://"):
        raise ValueError(f"Refusing non-HTTPS upstream URL: {url!r}")
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "studio-org-dot-github-upstream-watch/1.0",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        raw = resp.read().decode("utf-8")
    return json.loads(raw)


def _hook_stanza_errors(rel: str, text: str) -> list[str]:
    """Bind every external hook stanza's repository to the reviewed publisher of each hook id it runs."""
    reviewed_repos = {r.casefold(): r for r in REVIEWED_HOOK_SOURCES.values()}
    stanzas: list[tuple[int, str, list[str]]] = []
    current: tuple[int, str, list[str]] | None = None
    indent = -1
    for lineno, line in enumerate(text.splitlines(), start=1):
        if m := HOOK_REPO_LINE_RE.match(line):
            current = (lineno, m.group(2), [])
            indent = len(m.group(1))
            stanzas.append(current)
        elif current is not None and line.strip() and len(line) - len(line.lstrip()) <= indent:
            current = None
        elif current is not None and (m := HOOK_ID_LINE_RE.match(line)):
            current[2].append(m.group(1))
    errors: list[str] = []
    for lineno, url, hook_ids in stanzas:
        if url == "local":
            continue
        slug = url.removeprefix("https://github.com/").rstrip("/")
        where = f"{rel}:{lineno}"
        if not url.startswith("https://github.com/") or slug.casefold() not in reviewed_repos:
            errors.append(f"{where}: hook repository {url!r} is not a reviewed pre-commit publisher")
            continue
        if not hook_ids:
            errors.append(f"{where}: hook repository {slug} declares no hook ids to bind")
        for hook_id in hook_ids:
            expected = REVIEWED_HOOK_SOURCES.get(hook_id)
            if expected is None:
                errors.append(f"{where}: hook id {hook_id!r} has no reviewed publisher")
            elif expected.casefold() != slug.casefold():
                errors.append(f"{where}: hook id {hook_id!r} is reviewed for {expected}, not {slug}")
    return errors


def _parse_upstream_md(upstream_md_path: Path, errors: list[str]) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for lineno, raw_line in enumerate(upstream_md_path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped.startswith("| `"):
            continue
        m = UPSTREAM_ROW_RE.match(stripped)
        if not m:
            errors.append(f"UPSTREAM.md:{lineno}: malformed register table row")
            continue
        comp, pin, lic, url, date_verified, role, origin = [g.strip() for g in m.groups()]
        if comp in rows:
            errors.append(f"UPSTREAM.md:{lineno}: duplicate component {comp!r}")
            continue
        rows[comp] = {
            "pin": pin,
            "license": lic,
            "url": url,
            "repo": url.removeprefix("https://github.com/").rstrip("/"),
            "date_verified": date_verified,
            "role": role,
            "origin": origin,
        }
    return rows


def check_parity(repo_root: Path) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Run fail-closed offline parity checks and return (errors, upstream_targets)."""
    errors: list[str] = []
    manifest_path = repo_root / "STUDIO_ORG_MANIFEST.json"
    overlays_path = repo_root / "STARRED_DOMAIN_OVERLAYS.json"
    upstream_map_path = repo_root / "upstream-map.toml"
    upstream_md_path = repo_root / "UPSTREAM.md"
    mise_path = repo_root / "mise.toml"
    pyproject_path = repo_root / "pyproject.toml"
    precommit_path = repo_root / ".pre-commit-config.yaml"
    ci_tmpl_path = (
        repo_root / "templates" / "tier0-project-scaffold" / ".github" / "workflows" / "ci.yml.tmpl"
    )
    wf_dir = repo_root / ".github" / "workflows"

    for rel in REQUIRED_PARITY_FILES:
        if not (repo_root / rel).is_file():
            errors.append(f"Missing required parity file: {rel}")
    if errors:
        return errors, {}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    overlays = json.loads(overlays_path.read_text(encoding="utf-8"))
    upstream_map = tomllib.loads(upstream_map_path.read_text(encoding="utf-8"))
    mise_cfg = tomllib.loads(mise_path.read_text(encoding="utf-8"))
    pyproject_cfg = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    precommit_text = precommit_path.read_text(encoding="utf-8")

    pinned_raw = manifest.get("pinned_toolchain", {})
    if not isinstance(pinned_raw, dict) or not pinned_raw:
        return ["STUDIO_ORG_MANIFEST.json missing non-empty pinned_toolchain"], {}
    pinned_norm = {_norm_key(k): str(v).strip() for k, v in pinned_raw.items()}

    # Orca pin parity within manifest
    orca_rule_pin = str(manifest.get("tier0_foundation_rule", {}).get("orca_version_pin", "")).strip()
    if orca_rule_pin != pinned_norm.get("orca", ""):
        errors.append(
            f"tier0_foundation_rule.orca_version_pin={orca_rule_pin!r} "
            f"!= pinned_toolchain.orca={pinned_norm.get('orca')!r}"
        )

    # 1. STUDIO_ORG_MANIFEST.json["pinned_toolchain"] <-> upstream-map.toml [toolchain]
    toml_tools = upstream_map.get("toolchain", {})
    if not isinstance(toml_tools, dict) or not toml_tools:
        errors.append("upstream-map.toml missing non-empty [toolchain] table")
        return errors, {}

    md_rows = _parse_upstream_md(upstream_md_path, errors)
    targets: dict[str, dict[str, Any]] = {}
    for raw_key, entry in sorted(toml_tools.items()):
        norm_k = _norm_key(raw_key)
        pin = str(entry.get("pin", "")).strip()
        repo_url = str(entry.get("repo", "")).strip()
        gh_repo = repo_url.removeprefix("https://github.com/").rstrip("/")
        if norm_k not in pinned_norm:
            errors.append(f"upstream-map.toml [toolchain.{raw_key}] missing from pinned_toolchain")
        elif pinned_norm[norm_k] != pin:
            errors.append(
                f"upstream-map.toml {raw_key}={pin!r} != "
                f"STUDIO_ORG_MANIFEST pinned_toolchain={pinned_norm[norm_k]!r}"
            )
        # Publisher identity comes from the reviewed binding, never from the map URL under examination; the
        # map and the UPSTREAM.md register must both agree with it (ADR-0003).
        reviewed = REVIEWED_TOOL_SOURCES.get(norm_k)
        if reviewed is None:
            errors.append(f"upstream-map.toml [toolchain.{raw_key}] has no reviewed publisher/repository")
        else:
            if not repo_url.startswith("https://github.com/") or gh_repo.casefold() != reviewed.casefold():
                errors.append(
                    f"upstream-map.toml {raw_key} repo {repo_url!r} != reviewed source https://github.com/{reviewed}"
                )
            row = md_rows.get(reviewed)
            if row is None:
                errors.append(f"UPSTREAM.md missing reviewed component {reviewed!r} ({raw_key})")
            else:
                if row["repo"].casefold() != reviewed.casefold():
                    errors.append(
                        f"UPSTREAM.md {reviewed} source URL {row['url']!r} != reviewed https://github.com/{reviewed}"
                    )
                if row["pin"].lstrip("v") != pinned_norm.get(norm_k, "").lstrip("v"):
                    errors.append(
                        f"UPSTREAM.md {reviewed} pin={row['pin']!r} != pinned_toolchain "
                        f"{pinned_norm.get(norm_k, '')!r} ({norm_k})"
                    )
        package, provenance_claimed = PYPI_PACKAGES.get(norm_k, ("", False))
        targets[raw_key] = {
            "category": "toolchain",
            "repo": reviewed or gh_repo,
            "pinned": pin,
            "expected_sha": None,
            "pypi_package": package,
            "provenance_claimed": provenance_claimed,
        }

    # 2. mise.toml [tools] exact pins <-> pinned_toolchain (ADR-0003: floating prefixes are rejected)
    mise_tools = mise_cfg.get("tools", {})
    for tool_name, tool_ver in sorted(mise_tools.items()):
        if tool_name == "python":
            continue
        norm_k = _norm_key(tool_name)
        if norm_k not in pinned_norm:
            errors.append(f"mise.toml tool {tool_name!r} missing from pinned_toolchain")
            continue
        expected = pinned_norm[norm_k].lstrip("v")
        if str(tool_ver).strip() != expected:
            errors.append(
                f"mise.toml {tool_name}={tool_ver!r} != pinned_toolchain {expected!r} "
                "(exact pin required; floating prefixes rejected)"
            )

    # 3. pyproject.toml [dependency-groups].dev <-> pinned_toolchain
    dev_deps = pyproject_cfg.get("dependency-groups", {}).get("dev", [])
    expected_dev = {
        "ruff": f"ruff=={pinned_norm.get('ruff', '')}",
        "ast-grep-cli": f"ast-grep-cli=={pinned_norm.get('ast_grep', '')}",
    }
    for pkg, expected_spec in expected_dev.items():
        if expected_spec not in dev_deps:
            errors.append(f"pyproject.toml [dependency-groups].dev missing {expected_spec!r} ({pkg})")

    # 4. .pre-commit-config.yaml frozen revs <-> pinned_toolchain
    pc_revs = {repo.lower(): ver for repo, ver in PRECOMMIT_REV_RE.findall(precommit_text)}
    expected_pc = {
        "astral-sh/ruff-pre-commit": pinned_norm.get("ruff", "").lstrip("v"),
        "gitleaks/gitleaks": pinned_norm.get("gitleaks", "").lstrip("v"),
        "zizmorcore/zizmor-pre-commit": pinned_norm.get("zizmor", "").lstrip("v"),
    }
    for repo_slug, expected_ver in expected_pc.items():
        got = pc_revs.get(repo_slug)
        if got is None:
            errors.append(f".pre-commit-config.yaml missing frozen rev for {repo_slug}")
        elif got.lstrip("v") != expected_ver:
            errors.append(f".pre-commit-config.yaml {repo_slug} frozen={got!r} != {expected_ver!r}")

    # 4b. Every pre-commit rev (control plane, scaffold template, scaffold generator) is an immutable
    #     40-char SHA with a reviewed frozen tag, identical per upstream repo across all sources.
    precommit_pins: dict[str, tuple[str, str, str]] = {}
    for rel in PRECOMMIT_PIN_SOURCES:
        src = repo_root / rel
        if not src.is_file():
            errors.append(f"Missing pre-commit pin source: {rel}")
            continue
        src_text = src.read_text(encoding="utf-8")
        errors.extend(_hook_stanza_errors(rel, src_text))
        for slug, rev, frozen in PRECOMMIT_PIN_RE.findall(src_text):
            if not SHA40_RE.fullmatch(rev) or not frozen:
                errors.append(
                    f"{rel}: floating pre-commit rev {rev!r} for {slug} (need 40-char SHA + frozen tag)"
                )
                continue
            seen = precommit_pins.setdefault(slug, (rev.lower(), frozen, rel))
            if seen[:2] != (rev.lower(), frozen):
                errors.append(
                    f"{rel}: {slug} pin {rev[:12]} ({frozen}) diverges from "
                    f"{seen[2]} {seen[0][:12]} ({seen[1]})"
                )
    reviewed_hook_repos = {r.casefold(): r for r in REVIEWED_HOOK_SOURCES.values()}
    for slug, (sha, frozen, _rel) in sorted(precommit_pins.items()):
        if slug.casefold() not in reviewed_hook_repos:
            continue  # already reported by _hook_stanza_errors; never becomes a target
        targets[f"pre-commit:{slug}"] = {
            "category": "pre-commit-hook",
            "repo": reviewed_hook_repos[slug.casefold()],
            "pinned": frozen,
            "expected_sha": sha,
            "pypi_package": "",
            "provenance_claimed": False,
        }

    # 5. UPSTREAM.md register (parsed above) <-> workflow SHAs.
    # Verify every external GitHub Action in .github/workflows/*.yml & ci.yml.tmpl is 40-char SHA pinned
    # and matches UPSTREAM.md
    wf_files = sorted(wf_dir.glob("*.yml")) + [ci_tmpl_path]
    for wf in wf_files:
        rel_wf = wf.relative_to(repo_root)
        for lineno, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), start=1):
            um = USES_RE.match(line)
            if not um:
                continue
            target = um.group(1).strip()
            if target.startswith("./") or target.startswith("$/") or target.startswith("docker://"):
                continue
            if "@" not in target:
                errors.append(f"{rel_wf}:{lineno}: missing @SHA pin on {target!r}")
                continue
            action_repo, sha = target.split("@", 1)
            if not SHA40_RE.fullmatch(sha):
                errors.append(f"{rel_wf}:{lineno}: non-40-char SHA on {target!r}")
                continue
            if action_repo not in md_rows:
                errors.append(f"{rel_wf}:{lineno}: action {action_repo!r} missing from UPSTREAM.md")
            elif md_rows[action_repo]["pin"] != sha:
                errors.append(
                    f"{rel_wf}:{lineno}: {action_repo} SHA {sha} != UPSTREAM.md {md_rows[action_repo]['pin']}"
                )

    for comp, row in sorted(md_rows.items()):
        if SHA40_RE.fullmatch(row["pin"]):
            m_tag = re.search(r"`(v\d+[^`]*)`", row["role"])
            if not m_tag:
                errors.append(
                    f"UPSTREAM.md {comp}: SHA pin lacks a reviewed `vX.Y.Z` tag for identity checks"
                )
            # Workflows consume `uses: <component>@<sha>`; the register URL must name that same publisher and
            # repository, so a mirror URL can never stand in for the consumed action.
            if row["repo"].casefold() != comp.casefold():
                errors.append(
                    f"UPSTREAM.md {comp}: source URL {row['url']!r} does not name the consumed "
                    f"publisher/repository {comp!r}"
                )
            targets[comp] = {
                "category": "github-action",
                "repo": comp,
                "pinned": m_tag.group(1) if m_tag else row["pin"],
                "expected_sha": row["pin"].lower(),
                "pypi_package": "",
                "provenance_claimed": False,
            }

    # 6. Workflow & template tool pin checks
    py_gate_text = (wf_dir / "_tier0-python-gate.yml").read_text(encoding="utf-8")
    sec_gate_text = (wf_dir / "_tier0-security-gate.yml").read_text(encoding="utf-8")
    web_gate_text = (wf_dir / "_tier0-web-creative-gate.yml").read_text(encoding="utf-8")
    ci_text = (wf_dir / "ci.yml").read_text(encoding="utf-8")
    ci_tmpl_text = ci_tmpl_path.read_text(encoding="utf-8")

    workflow_pin_checks = [
        ("_tier0-python-gate.yml", py_gate_text, f'default: "{pinned_norm.get("uv", "")}"'),
        ("_tier0-python-gate.yml", py_gate_text, f"ruff=={pinned_norm.get('ruff', '')}"),
        ("_tier0-python-gate.yml", py_gate_text, f"ast-grep-cli=={pinned_norm.get('ast_grep', '')}"),
        ("_tier0-security-gate.yml", sec_gate_text, f'default: "{pinned_norm.get("zizmor", "")}"'),
        ("_tier0-security-gate.yml", sec_gate_text, f'default: "v{pinned_norm.get("trivy", "")}"'),
        ("_tier0-security-gate.yml", sec_gate_text, f"v{pinned_norm.get('gitleaks', '')}"),
        ("_tier0-web-creative-gate.yml", web_gate_text, f'default: "{pinned_norm.get("uv", "")}"'),
        ("ci.yml", ci_text, f'uv-version: "{pinned_norm.get("uv", "")}"'),
        ("ci.yml", ci_text, f'zizmor-version: "{pinned_norm.get("zizmor", "")}"'),
        ("ci.yml", ci_text, f'trivy-version: "v{pinned_norm.get("trivy", "")}"'),
        ("ci.yml.tmpl", ci_tmpl_text, f'version: "{pinned_norm.get("uv", "")}"'),
        ("ci.yml.tmpl", ci_tmpl_text, f"ruff=={pinned_norm.get('ruff', '')}"),
        ("ci.yml.tmpl", ci_tmpl_text, f"ast-grep-cli=={pinned_norm.get('ast_grep', '')}"),
        ("ci.yml.tmpl", ci_tmpl_text, f"v{pinned_norm.get('gitleaks', '')}"),
        ("ci.yml.tmpl", ci_tmpl_text, f'version: "v{pinned_norm.get("trivy", "")}"'),
        ("ci.yml.tmpl", ci_tmpl_text, f'version: "{pinned_norm.get("zizmor", "")}"'),
    ]
    for label, content, token in workflow_pin_checks:
        if token not in content:
            errors.append(f"{label} missing expected pinned token: {token!r}")

    # 7. STARRED_DOMAIN_OVERLAYS.json SPDX OSI allowlist parity
    json_allowlist = set(overlays.get("audit_summary", {}).get("osi_allowlist", []))
    if json_allowlist != EXPECTED_OSI_ALLOWLIST:
        errors.append(
            "STARRED_DOMAIN_OVERLAYS.json osi_allowlist drift: "
            f"{sorted(json_allowlist)} != {sorted(EXPECTED_OSI_ALLOWLIST)}"
        )

    return errors, targets


def _https_api_get(path: str, token: str) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        return _https_get_json(f"https://api.github.com/{path}", headers=headers)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpstreamNotFound(path) from exc
        raise UpstreamLookupError(f"GET {path}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError, ValueError) as exc:
        raise UpstreamLookupError(f"GET {path}: {type(exc).__name__}") from exc


def _api_get_once(path: str) -> Any:
    gh_bin = shutil.which("gh")
    if not gh_bin:
        return _https_api_get(path, os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "")
    try:
        proc = subprocess.run([gh_bin, "api", path], capture_output=True, text=True, timeout=20, check=False)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise UpstreamLookupError(f"gh api {path}: {type(exc).__name__}") from exc
    if proc.returncode == 0:
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise UpstreamLookupError(f"gh api {path}: non-JSON response") from exc
    if "HTTP 404" in proc.stderr:
        raise UpstreamNotFound(path)
    if "HTTP 403" in proc.stderr:
        # Some orgs reject repo-scoped job tokens (observed: aquasecurity on hosted runs 47454512580 and
        # 47454947144); the same public endpoint is read anonymously instead of degrading the receipt.
        return _https_api_get(path, "")
    http_status = re.search(r"HTTP \d{3}", proc.stderr)
    raise UpstreamLookupError(
        f"gh api {path}: exit {proc.returncode}" + (f" ({http_status.group(0)})" if http_status else "")
    )


def _api_get(path: str, attempts: int = 2) -> Any:
    """GET a GitHub REST path via `gh api` or HTTPS; 404 is definitive, transport errors retry once."""
    for attempt in range(1, attempts + 1):
        try:
            return _api_get_once(path)
        except UpstreamLookupError:
            if attempt == attempts:
                raise
    raise UpstreamLookupError(path)


def _query_github(repo: str, pinned: str) -> tuple[str, str]:
    is_prerelease = bool(PRERELEASE_RE.search(pinned))
    paths = (
        [f"repos/{repo}/releases?per_page=1", f"repos/{repo}/tags?per_page=1"]
        if is_prerelease
        else [
            f"repos/{repo}/releases/latest",
            f"repos/{repo}/releases?per_page=1",
            f"repos/{repo}/tags?per_page=1",
        ]
    )
    for path in paths:
        try:
            data = _api_get(path)
        except (UpstreamNotFound, UpstreamLookupError):
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict):
            data = data[0]
        if isinstance(data, dict):
            tag = str(data.get("tag_name") or data.get("name") or "")
            if tag:
                return tag, str(data.get("published_at") or "")
    return "unknown", ""


def _ls_remote_tags(repo: str, tags: list[str]) -> dict[str, str]:
    """Resolve tags to commits over anonymous git (peeled for annotated tags); absent tags are omitted."""
    git_bin = shutil.which("git")
    if not git_bin:
        raise UpstreamLookupError("git executable not found")
    patterns = [p for tag in tags for p in (f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}")]
    try:
        proc = subprocess.run(
            [git_bin, "ls-remote", "--tags", f"https://github.com/{repo}.git", *patterns],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise UpstreamLookupError(f"git ls-remote {repo}: {type(exc).__name__}") from exc
    if proc.returncode != 0:
        raise UpstreamLookupError(f"git ls-remote {repo}: exit {proc.returncode}")
    refs = {
        ref: sha.lower() for sha, _, ref in (ln.partition("\t") for ln in proc.stdout.splitlines()) if ref
    }
    resolved: dict[str, str] = {}
    for tag in tags:
        commit = refs.get(f"refs/tags/{tag}^{{}}") or refs.get(f"refs/tags/{tag}")
        if commit:
            resolved[tag] = commit
    return resolved


def _repo_metadata_gaps(meta: Any) -> list[str]:
    """Fields missing from a REST repository payload; any gap leaves canonical identity undetermined."""
    if not isinstance(meta, dict):
        return ["payload"]
    gaps = [] if isinstance(meta.get("full_name"), str) and meta["full_name"] else ["full_name"]
    return gaps + [flag for flag in ("fork", "archived", "disabled") if not isinstance(meta.get(flag), bool)]


def _verify_pin(repo: str, pinned: str, expected_sha: str | None) -> dict[str, Any]:
    """Verify the reviewed upstream is canonical and maintained, and classify the tag evidence for the pin.

    `git_object` is `matched` only when a reviewed 40-char SHA exists and the tag peels to it. Version-only
    pins have no reviewed object, so their tag is merely `observed` (it exists today) and is never counted as
    verified.
    """
    claimed = "unresolved" if expected_sha else "not-claimed"

    def fail(kind: str, detail: str, git_object: str = claimed, tag: str = "unresolved", **extra: str):
        return {"failure": kind, "detail": detail, "git_object": git_object, "version_tag": tag, **extra}

    try:
        meta = _api_get(f"repos/{repo}")
        gaps = _repo_metadata_gaps(meta)
        if gaps:
            return fail("unresolved", f"repos/{repo}: incomplete repository metadata ({', '.join(gaps)})")
        if meta["archived"] or meta["disabled"]:
            return fail("archived", "upstream repository is archived or disabled")
        if meta["full_name"].casefold() != repo.casefold() or meta["fork"]:
            return fail(
                "non-canonical", f"reviewed {repo} resolves to {meta['full_name']} (fork={meta['fork']})"
            )
        candidates = [pinned] if pinned.startswith("v") else [pinned, f"v{pinned}"]
        resolved = _ls_remote_tags(repo, candidates)
        tag = next((c for c in candidates if c in resolved), None)
        if tag is None:
            return fail("pin-withdrawn", f"tag {'/'.join(candidates)} not found upstream", tag="absent")
        commit = resolved[tag]
        if not SHA40_RE.fullmatch(commit):
            return fail("lookup-failed", f"tag {tag} did not resolve to a 40-char commit")
        if expected_sha and commit != expected_sha.lower():
            return fail(
                "identity-mismatch",
                f"tag {tag} -> {commit[:12]} != pinned {expected_sha[:12]}",
                git_object="mismatched",
                tag="observed",
                verified_tag=tag,
                resolved_commit=commit,
            )
        return {
            "failure": "",
            "detail": f"tag {tag} -> {commit[:12]}"
            + ("" if expected_sha else " (observed; no reviewed SHA)"),
            "git_object": "matched" if expected_sha else "not-claimed",
            "version_tag": "observed",
            "verified_tag": tag,
            "resolved_commit": commit,
        }
    except UpstreamNotFound as exc:
        return fail("lookup-failed", f"not found: {exc}")
    except UpstreamLookupError as exc:
        return fail("lookup-failed", str(exc))


def _pypi_get(path: str, attempts: int = 2) -> Any:
    """GET a PyPI JSON path; HTTP 404 is definitive, every other failure retries once then raises."""
    headers = {"Accept": "application/vnd.pypi.integrity.v1+json"} if path.startswith("integrity/") else None
    for attempt in range(1, attempts + 1):
        try:
            return _https_get_json(f"https://pypi.org/{path}", headers=headers)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise UpstreamNotFound(path) from exc
            if attempt == attempts:
                raise UpstreamLookupError(f"GET pypi {path}: HTTP {exc.code}") from exc
        except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError, ValueError) as exc:
            if attempt == attempts:
                raise UpstreamLookupError(f"GET pypi {path}: {type(exc).__name__}") from exc
    raise UpstreamLookupError(path)


def _query_pypi_latest(pkg: str) -> str:
    """Latest PyPI version (advisory drift only); anything but a non-empty string is `unknown`."""
    try:
        data = _pypi_get(f"pypi/{pkg}/json")
    except (UpstreamNotFound, UpstreamLookupError):
        return "unknown"
    info = data.get("info") if isinstance(data, dict) else None
    ver = info.get("version") if isinstance(info, dict) else None
    return ver.strip() if isinstance(ver, str) and ver.strip() else "unknown"


def _attested_subjects(attestation: Any) -> set[tuple[str, str]] | None:
    try:
        statement = json.loads(base64.b64decode(attestation["envelope"]["statement"], validate=True))
        return {(str(s["name"]), str(s["digest"]["sha256"]).lower()) for s in statement["subject"]}
    except (KeyError, TypeError, ValueError, binascii.Error):
        return None


def _provenance_problem(prov: Any, filename: str, digest: str, repo: str) -> tuple[str, str] | None:
    """Return (failure, detail) unless every PyPI attestation bundle binds this file to the reviewed repo."""
    bundles = prov.get("attestation_bundles") if isinstance(prov, dict) else None
    if not isinstance(bundles, list) or not bundles:
        return "unresolved", "no attestation bundles"
    for bundle in bundles:
        publisher = bundle.get("publisher") if isinstance(bundle, dict) else None
        attestations = bundle.get("attestations") if isinstance(bundle, dict) else None
        if not isinstance(publisher, dict) or not isinstance(attestations, list) or not attestations:
            return "unresolved", "malformed attestation bundle"
        if (
            publisher.get("kind") != "GitHub"
            or str(publisher.get("repository", "")).casefold() != repo.casefold()
        ):
            return "identity-mismatch", (
                f"publisher {publisher.get('kind')}:{publisher.get('repository')} != GitHub:{repo}"
            )
        for attestation in attestations:
            subjects = _attested_subjects(attestation)
            if subjects is None:
                return "unresolved", "malformed attestation statement"
            if (filename, digest) not in subjects:
                return "identity-mismatch", "attested subject digest != PyPI sha256"
    return None


def _norm_project(name: str) -> str:
    """PEP 503 normalized project name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _distribution_identity(filename: Any) -> tuple[str, str] | None:
    """(project, version) parsed from a wheel or sdist filename; None for anything else."""
    if not isinstance(filename, str) or not filename or any(c.isspace() or c in "/\\" for c in filename):
        return None
    if filename.endswith(".whl"):
        # {name}-{version}(-{build tag})?-{python tag}-{abi tag}-{platform tag}.whl (PyPA); a build tag
        # starts with an ASCII digit (packaging 26.3 `parse_wheel_filename`).
        parts = filename[: -len(".whl")].split("-")
        if len(parts) not in (5, 6) or not all(parts):
            return None
        if len(parts) == 6 and not WHEEL_BUILD_TAG_RE.match(parts[2]):
            return None
        return parts[0], parts[1]
    for ext in (".tar.gz", ".zip"):
        if filename.endswith(ext):
            name, sep, version = filename[: -len(ext)].rpartition("-")
            return (name, version) if sep and name and version else None
    return None


def _verify_package(pkg: str, version: str, repo: str, provenance_claimed: bool) -> dict[str, Any]:
    """Verify the exact pinned PyPI release is usable; where provenance is claimed, that it is attested."""
    ver = version.lstrip("v")

    def result(failure: str, state: str, detail: str, **extra: Any) -> dict[str, Any]:
        return {"failure": failure, "package": state, "package_detail": detail, **extra}

    try:
        data = _pypi_get(f"pypi/{pkg}/{ver}/json")
    except UpstreamNotFound:
        return result("pin-withdrawn", "withdrawn", f"{pkg}=={ver} is not published on PyPI")
    except UpstreamLookupError as exc:
        return result("lookup-failed", "unavailable", str(exc))
    info = data.get("info") if isinstance(data, dict) else None
    files = data.get("urls") if isinstance(data, dict) else None
    if not isinstance(info, dict) or not isinstance(files, list) or not isinstance(info.get("version"), str):
        return result("unresolved", "unresolved", f"{pkg}=={ver}: incomplete PyPI release metadata")
    if not isinstance(info.get("name"), str) or not info["name"].strip():
        return result("unresolved", "unresolved", f"{pkg}=={ver}: PyPI release metadata names no project")
    if _norm_project(info["name"]) != _norm_project(pkg):
        return result("identity-mismatch", "mismatched", f"PyPI answered project {info['name']!r} for {pkg}")
    if info["version"] != ver:
        return result(
            "identity-mismatch", "mismatched", f"PyPI answered {info['version']!r} for {pkg}=={ver}"
        )
    if info.get("yanked") is True:
        return result("pin-withdrawn", "withdrawn", f"{pkg}=={ver}: release is yanked")
    usable: list[tuple[str, str]] = []
    for entry in files:
        if not isinstance(entry, dict) or not isinstance(entry.get("filename"), str):
            return result("unresolved", "unresolved", f"{pkg}=={ver}: incomplete file metadata")
        dist = _distribution_identity(entry["filename"])
        if dist is None:
            return result(
                "unresolved", "unresolved", f"{pkg}=={ver}: {entry['filename']!r} is not a distribution"
            )
        if _norm_project(dist[0]) != _norm_project(pkg) or dist[1].lower() != ver.lower():
            return result(
                "identity-mismatch", "mismatched", f"{entry['filename']} is not a {pkg}=={ver} distribution"
            )
        if not isinstance(entry.get("yanked"), bool):
            return result("unresolved", "unresolved", f"{entry['filename']}: yanked state missing")
        if entry["yanked"]:
            continue
        digests = entry.get("digests")
        digest = digests.get("sha256") if isinstance(digests, dict) else None
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            return result("unresolved", "unresolved", f"{entry['filename']}: missing sha256 digest")
        usable.append((entry["filename"], digest))
    if not usable:
        reason = "every file is yanked" if files else "empty file set"
        return result("pin-withdrawn", "withdrawn", f"{pkg}=={ver}: {reason}")
    usable.sort()
    extra = {
        "package_files": len(usable),
        "package_digest": hashlib.sha256("".join(f"{d}  {n}\n" for n, d in usable).encode()).hexdigest(),
    }
    if not provenance_claimed:
        return result(
            "", "published", f"{pkg}=={ver}: {len(usable)} usable files (no provenance claimed)", **extra
        )
    for name, digest in usable:
        try:
            prov = _pypi_get(f"integrity/{pkg}/{ver}/{name}/provenance")
        except UpstreamNotFound:
            return result("unresolved", "unresolved", f"{name}: claimed provenance is absent", **extra)
        except UpstreamLookupError as exc:
            return result("lookup-failed", "unavailable", str(exc), **extra)
        problem = _provenance_problem(prov, name, digest, repo)
        if problem:
            failure, detail = problem
            state = "mismatched" if failure == "identity-mismatch" else "unresolved"
            return result(failure, state, f"{name}: {detail}", **extra)
    return result(
        "", "provenance-verified", f"{pkg}=={ver}: {len(usable)} files attested by GitHub {repo}", **extra
    )


def _normalize_tag(tag: str) -> str:
    t = tag.strip()
    if "@" in t and not t.startswith("v"):
        t = t.rsplit("@", 1)[-1]
    for prefix in ("rust-v", "py-v", "py-", "v"):
        if t.startswith(prefix):
            t = t[len(prefix) :]
            break
    return t


def run_online_checks(targets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for key in sorted(targets.keys()):
        entry = targets[key]
        repo = str(entry.get("repo", "")).strip()
        pinned = str(entry.get("pinned", "")).strip()
        pypi_pkg = str(entry.get("pypi_package") or "").strip()
        provenance_claimed = bool(entry.get("provenance_claimed"))
        expected_sha = entry.get("expected_sha") or None

        identity = (
            _verify_pin(repo, pinned, expected_sha)
            if repo
            else {
                "failure": "lookup-failed",
                "detail": "no upstream repository declared",
                "git_object": "unresolved" if expected_sha else "not-claimed",
                "version_tag": "unresolved",
            }
        )
        package = (
            _verify_package(pypi_pkg, pinned, repo, provenance_claimed)
            if pypi_pkg
            else {"failure": "", "package": "not-claimed", "package_detail": ""}
        )
        latest_github, published_at = _query_github(repo, pinned) if repo else ("unknown", "")
        latest_pypi = _query_pypi_latest(pypi_pkg) if pypi_pkg else ""

        # Drift for a consumed package is judged on its registry only; no cross-channel fallback.
        latest_val: str | None = None
        if pypi_pkg:
            latest_val = latest_pypi if latest_pypi != "unknown" else None
        elif latest_github != "unknown":
            latest_val = _normalize_tag(latest_github)

        if identity["failure"]:
            status = identity["failure"]
        elif package["failure"]:
            status = package["failure"]
        elif latest_val is None:
            status = "lookup-failed"
        elif latest_val != pinned.lstrip("v"):
            status = "drift-available"
        else:
            status = "current"

        items.append(
            {
                "name": key,
                "category": entry.get("category", ""),
                "repo": repo,
                "pypi_package": pypi_pkg or None,
                "provenance_claimed": provenance_claimed,
                "pinned": pinned,
                "expected_sha": expected_sha,
                "verified_tag": identity.get("verified_tag"),
                "resolved_commit": identity.get("resolved_commit"),
                "identity_detail": identity["detail"],
                "evidence": {
                    "git_object": identity["git_object"],
                    "version_tag": identity["version_tag"],
                    "package": package["package"],
                },
                "package_detail": package["package_detail"] or None,
                "package_files": package.get("package_files"),
                "package_digest": package.get("package_digest"),
                "latest_github": latest_github,
                "latest_pypi": latest_pypi or None,
                "published_at": published_at,
                "status": status,
            }
        )
    return items


def _counts(items: list[dict[str, Any]]) -> dict[str, int]:
    """Counts per evidence class; nothing counts as verified unless that class of evidence was verified."""
    ev = [i["evidence"] for i in items]
    version_only = [i for i in items if not i["expected_sha"]]
    return {
        "checked_count": len(items),
        "current_count": sum(1 for i in items if i["status"] == "current"),
        "drift_count": sum(1 for i in items if i["status"] == "drift-available"),
        "lookup_failed_count": sum(1 for i in items if i["status"] == "lookup-failed"),
        "integrity_failed_count": sum(1 for i in items if i["status"] in INTEGRITY_FAILURE_STATUSES),
        "git_object_claimed_count": sum(1 for i in items if i["expected_sha"]),
        "git_object_verified_count": sum(1 for e in ev if e["git_object"] == "matched"),
        "version_only_count": len(version_only),
        "version_tag_observed_count": sum(
            1 for i in version_only if i["evidence"]["version_tag"] == "observed"
        ),
        "package_claimed_count": sum(1 for i in items if i["pypi_package"]),
        "package_verified_count": sum(1 for e in ev if e["package"] in PACKAGE_VERIFIED),
        "provenance_claimed_count": sum(1 for i in items if i["provenance_claimed"]),
        "provenance_verified_count": sum(1 for e in ev if e["package"] == "provenance-verified"),
    }


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _input_paths(repo_root: Path) -> list[str]:
    """Every repository file the parity check and the receipt depend on, whether or not it exists."""
    rels = set(REQUIRED_PARITY_FILES) | set(PRECOMMIT_PIN_SOURCES) | {CHECKER_REL}
    wf_dir = repo_root / ".github" / "workflows"
    rels |= {str(p.relative_to(repo_root)) for p in wf_dir.glob("*.yml")} if wf_dir.is_dir() else set()
    return sorted(rels)


def _input_inventory(repo_root: Path) -> list[dict[str, str | None]]:
    """sha256 of every input; `None` records an input that is absent from the checkout."""
    return [
        {"path": rel, "sha256": _sha256_file(repo_root / rel) if (repo_root / rel).is_file() else None}
        for rel in _input_paths(repo_root)
    ]


def _snapshot_inputs(repo_root: Path) -> dict[str, bytes | None]:
    """Read every input exactly once; `None` records an absent (or non-regular) input."""
    snapshot: dict[str, bytes | None] = {}
    for rel in _input_paths(repo_root):
        path = repo_root / rel
        snapshot[rel] = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    return snapshot


def _snapshot_parity(snapshot: dict[str, bytes | None]) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Run the parity decision on the captured bytes, never on the live checkout."""
    with tempfile.TemporaryDirectory(prefix="upstream-drift-snapshot-") as tmp:
        root = Path(tmp)
        for rel, data in snapshot.items():
            if data is not None:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_bytes(data)
        return check_parity(root)


def _git_blob_id(data: bytes, oid_len: int) -> str:
    algo = hashlib.sha1 if oid_len == 40 else hashlib.sha256
    return algo(b"blob %d\0" % len(data) + data).hexdigest()


def _git(repo_root: Path, *args: str) -> str:
    git_bin = shutil.which("git")
    if not git_bin:
        raise UnpublishableReport("git executable not found; the source checkout cannot be attributed")
    try:
        proc = subprocess.run(
            [git_bin, "-C", str(repo_root), *args],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise UnpublishableReport(f"git {args[0]}: {type(exc).__name__}") from exc
    if proc.returncode != 0:
        raise UnpublishableReport(f"git {args[0]}: exit {proc.returncode} (not an attributable checkout)")
    return proc.stdout


def _source_binding(
    repo_root: Path,
    inputs: list[str],
    measured: dict[str, str | None] | None = None,
    snapshot: dict[str, bytes | None] | None = None,
) -> dict[str, Any]:
    """Bind to one immutable commit: input bytes equal its blobs, and GITHUB_SHA (if set) agrees.

    HEAD is resolved exactly once; the tree listing and every blob comparison use that captured commit ID, so
    a checkout that moves mid-run cannot pair the named commit with another revision's bytes. When `measured`
    (path -> sha256 or None, as recorded in the report) is given, the bytes compared with the commit's blobs
    must also be the bytes those digests measured. When `snapshot` (path -> captured bytes) is given, those
    captured bytes, the ones the parity decision evaluated, are compared instead of re-reading the checkout.
    """
    repo_root = repo_root.resolve()
    lines = _git(repo_root, "rev-parse", "--show-toplevel", "--verify", "HEAD^{commit}").splitlines()
    if len(lines) != 2 or Path(lines[0]).resolve() != repo_root:
        raise UnpublishableReport("repo root is not the top level of its own git checkout")
    commit = lines[1].strip().lower()
    if not SHA40_RE.fullmatch(commit):
        raise UnpublishableReport("checked-out commit is not a 40-char SHA")
    # Compare every input with the committed tree byte for byte (git blob ids): a tracked input missing
    # from the checkout, an input HEAD lacks, or a changed byte all mean HEAD does not describe the inputs.
    committed: dict[str, tuple[str, str]] = {}
    listing = _git(
        repo_root, "ls-tree", "-r", "-z", "--full-tree", commit, "--", ".github/workflows", *inputs
    )
    for record in filter(None, listing.split("\0")):
        meta, _, path = record.partition("\t")
        mode, _kind, oid = meta.split(" ")
        committed[path] = (mode, oid.lower())
    wf_committed = {p for p in committed if re.fullmatch(r"\.github/workflows/[^/]+\.yml", p)}
    wf_inputs = {p for p in inputs if re.fullmatch(r"\.github/workflows/[^/]+\.yml", p)}
    mismatched = sorted(wf_committed ^ wf_inputs)
    for rel in inputs:
        path = repo_root / rel
        if snapshot is not None:
            captured = snapshot.get(rel)
            present, irregular = captured is not None, False
        else:
            present = path.is_file() and not path.is_symlink()
            irregular = path.is_symlink()
            captured = path.read_bytes() if present else None  # one read for blob id and digest
        if rel not in committed:
            if present or irregular or (measured is not None and measured.get(rel) is not None):
                mismatched.append(rel)
            continue
        mode, oid = committed[rel]
        if captured is None or mode not in ("100644", "100755"):
            mismatched.append(rel)
            continue
        data = captured
        if _git_blob_id(data, len(oid)) != oid or (
            measured is not None and measured.get(rel) != hashlib.sha256(data).hexdigest()
        ):
            mismatched.append(rel)
    if mismatched:
        raise UnpublishableReport(
            f"inputs differ from checked-out commit {commit[:12]}: {', '.join(sorted(set(mismatched))[:5])}"
        )
    github_sha = os.environ.get("GITHUB_SHA", "").strip().lower()
    if github_sha and github_sha != commit:
        raise UnpublishableReport(f"GITHUB_SHA {github_sha[:12]} != checked-out commit {commit[:12]}")
    return {"commit": commit, "inputs_match_commit": True}


def _run_binding() -> dict[str, Any]:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return {"kind": "local"}
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    if not (run_id.isdigit() and attempt.isdigit() and SHA40_RE.fullmatch(os.environ.get("GITHUB_SHA", ""))):
        raise UnpublishableReport("hosted run lacks GITHUB_RUN_ID/GITHUB_RUN_ATTEMPT/GITHUB_SHA")
    return {
        "kind": "github-actions",
        "repository": os.environ.get("GITHUB_REPOSITORY", ""),
        "workflow_ref": os.environ.get("GITHUB_WORKFLOW_REF", ""),
        "job": os.environ.get("GITHUB_JOB", ""),
        "run_id": int(run_id),
        "run_attempt": int(attempt),
    }


def _expected_inventory(targets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "repo": t["repo"],
            "pinned": t["pinned"],
            "expected_sha": t.get("expected_sha") or None,
            "pypi_package": t.get("pypi_package") or None,
            "provenance_claimed": bool(t.get("provenance_claimed")),
        }
        for name, t in sorted(targets.items())
    ]


def _expected_outcome(report: dict[str, Any]) -> str:
    inv = report["invocation"]
    if report["parity_errors"]:
        return "parity-failed"
    if not inv["online"]:
        return "parity-only"
    if report["checked_count"] == 0 or report["integrity_failed_count"]:
        return "integrity-failed"
    if inv["fail_on_drift"] and report["drift_count"]:
        return "drift-gated"
    return "pass"


def build_report(
    invocation: dict[str, Any],
    source: dict[str, Any],
    inputs: list[dict[str, str]],
    targets: dict[str, dict[str, Any]],
    parity_errors: list[str],
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "outcome": "",
        "exit_code": -1,
        "invocation": invocation,
        "run": _run_binding(),
        "source": source,
        "checker_sha256": _sha256_file(Path(__file__).resolve()),
        "inputs": inputs,
        "generated_at_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expected_targets": _expected_inventory(targets),
        "parity_errors": list(parity_errors),
        **_counts(items),
        "items": items,
    }
    report["outcome"] = _expected_outcome(report)
    report["exit_code"] = OUTCOME_EXIT_CODES[report["outcome"]]
    return report


def _check_item(item: dict[str, Any], expected: dict[str, Any]) -> str | None:
    for field in ("repo", "pinned", "expected_sha", "pypi_package", "provenance_claimed"):
        if item.get(field) != expected[field]:
            return f"{field}={item.get(field)!r} != expected {expected[field]!r}"
    status, ev = item.get("status"), item.get("evidence")
    if status not in ITEM_STATUSES or not isinstance(ev, dict):
        return f"invalid status/evidence {status!r}"
    git_obj, tag, pkg = ev.get("git_object"), ev.get("version_tag"), ev.get("package")
    if git_obj not in GIT_OBJECT_EVIDENCE or tag not in VERSION_TAG_EVIDENCE or pkg not in PACKAGE_EVIDENCE:
        return "evidence value outside its enum"
    if (git_obj == "not-claimed") != (not expected["expected_sha"]):
        return "git-object claim does not match the reviewed pin"
    if (pkg == "not-claimed") != (not expected["pypi_package"]):
        return "package claim does not match the reviewed package"
    if pkg == "provenance-verified" and not expected["provenance_claimed"]:
        return "provenance verified without a claim"
    files, digest = item.get("package_files"), item.get("package_digest")
    if pkg in PACKAGE_VERIFIED and not (
        type(files) is int and files > 0 and isinstance(digest, str) and SHA256_RE.fullmatch(digest)
    ):
        return "verified package lacks a positive usable-file count and a valid file-set digest"
    if pkg == "not-claimed" and (files is not None or digest is not None):
        return "package measurements on a row without a package claim"
    if git_obj == "matched" and item.get("resolved_commit") != expected["expected_sha"]:
        return "matched git object differs from the reviewed SHA"
    if tag == "observed" and not SHA40_RE.fullmatch(str(item.get("resolved_commit") or "")):
        return "observed tag lacks a resolved commit"
    if status not in INTEGRITY_FAILURE_STATUSES:
        if tag != "observed" or git_obj not in ("matched", "not-claimed"):
            return f"status {status} without verified tag evidence"
        if pkg not in ("not-claimed", *PACKAGE_VERIFIED):
            return f"status {status} without verified package evidence"
        if expected["provenance_claimed"] and pkg != "provenance-verified":
            return f"status {status} without the claimed provenance"
    return None


def validate_report(
    report: Any,
    repo_root: Path,
    invocation: dict[str, Any],
    targets: dict[str, dict[str, Any]],
    source: dict[str, Any],
) -> None:
    """Fail closed unless the report is complete, unique, consistent and bound to this invocation."""

    def bad(msg: str) -> UnpublishableReport:
        return UnpublishableReport(f"report validation failed: {msg}")

    repo_root = repo_root.resolve()

    if not isinstance(report, dict) or report.get("schema") != REPORT_SCHEMA:
        raise bad("schema")
    if report.get("invocation") != invocation:
        raise bad("invocation binding")
    if report.get("run") != _run_binding():
        raise bad("run/attempt binding")
    if report.get("source") != source or not SHA40_RE.fullmatch(str(source.get("commit", ""))):
        raise bad("source binding")
    checker = _sha256_file(Path(__file__).resolve())
    if report.get("checker_sha256") != checker or _sha256_file(repo_root / CHECKER_REL) != checker:
        raise bad("checker is not the checked-out scripts/check_upstream_drift.py")
    if report.get("inputs") != _input_inventory(repo_root):
        raise bad("input inventory changed since the parity check")
    if not UTC_STAMP_RE.fullmatch(str(report.get("generated_at_utc", ""))):
        raise bad("generated_at_utc")
    inventory = _expected_inventory(targets)
    if report.get("expected_targets") != inventory:
        raise bad("expected target inventory")
    items = report.get("items")
    if not isinstance(report.get("parity_errors"), list) or not isinstance(items, list):
        raise bad("parity_errors/items")
    if report["parity_errors"] or not invocation["online"]:
        if items:
            raise bad("items present without an online check")
    else:
        names = [i.get("name") if isinstance(i, dict) else None for i in items]
        if len(set(names)) != len(names):
            raise bad("duplicate item rows")
        if names != [t["name"] for t in inventory]:
            raise bad("item rows do not equal the expected target inventory")
        for item, expected in zip(items, inventory, strict=True):
            problem = _check_item(item, expected)
            if problem:
                raise bad(f"{item['name']}: {problem}")
    if any(report.get(k) != v for k, v in _counts(items).items()):
        raise bad("counts do not match item rows")
    outcome = _expected_outcome(report)
    if report.get("outcome") != outcome or report.get("exit_code") != OUTCOME_EXIT_CODES[outcome]:
        raise bad("outcome/exit_code")


def _publish(path: Path, text: str, invocation_id: str) -> None:
    """Stage under an invocation-unique name, verify the staged bytes, then atomically promote."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, staged_name = tempfile.mkstemp(
        prefix=f".{path.name}.{invocation_id}.", suffix=".partial", dir=path.parent
    )
    staged = Path(staged_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if staged.read_text(encoding="utf-8") != text:
            raise UnpublishableReport("staged report bytes differ from the validated report")
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def render_markdown(report: dict[str, Any]) -> str:
    run = report["run"]
    run_label = (
        f"run `{run['run_id']}` attempt `{run['run_attempt']}`" if run["kind"] != "local" else "local run"
    )
    lines = [
        "### Studio Org Weekly Upstream Release Drift Report",
        "",
        f"- Outcome: `{report['outcome']}` (exit `{report['exit_code']}`) | Source commit: "
        f"`{report['source']['commit']}` | {run_label} | Generated: `{report['generated_at_utc']}`",
        f"- Checked: `{report['checked_count']}` | Current: `{report['current_count']}` | "
        f"Drift Available: `{report['drift_count']}` | Lookup Failed: `{report['lookup_failed_count']}` | "
        f"Integrity Failed: `{report['integrity_failed_count']}`",
        f"- Pinned Git objects verified: `{report['git_object_verified_count']}/"
        f"{report['git_object_claimed_count']}` | Version-only tags observed (identity not verified): "
        f"`{report['version_tag_observed_count']}/{report['version_only_count']}` | PyPI releases verified: "
        f"`{report['package_verified_count']}/{report['package_claimed_count']}` | Package provenance "
        f"verified: `{report['provenance_verified_count']}/{report['provenance_claimed_count']}`",
    ]
    lines += [f"- Parity error: {err}" for err in report["parity_errors"]]
    if report["items"]:
        lines += [
            "",
            "| Component | Category | Pinned | Git Object | Tag Evidence | Package | GitHub Latest "
            "| PyPI Latest | Status |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    for item in report["items"]:
        ev = item["evidence"]
        lines.append(
            f"| `{item['name']}` | `{item['category']}` | `{item['pinned']}` | `{ev['git_object']}` | "
            f"`{item['identity_detail']}` | `{ev['package']}` | `{item['latest_github']}` | "
            f"`{item['latest_pypi'] or '-'}` | `{item['status']}` |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify offline upstream parity and online drift.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--check-parity", action="store_true", help="Run fail-closed offline parity checks")
    parser.add_argument("--online", action="store_true", help="Query live GitHub and PyPI endpoints")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--markdown-out", type=Path, default=None)
    parser.add_argument("--fail-on-drift", action="store_true")
    parser.add_argument(
        "--publish-output",
        type=Path,
        default=None,
        help="Append report-path/report-sha256 here (e.g. $GITHUB_OUTPUT) only after the report is promoted",
    )
    args = parser.parse_args(argv)
    if args.publish_output is not None and args.json_out is None:
        print("[FAIL] --publish-output requires --json-out", file=sys.stderr)
        return EXIT_UNPUBLISHABLE

    if not args.check_parity and not args.online:
        args.check_parity = True
    if args.json_out is not None:
        # A previous invocation's file must never survive as this invocation's report.
        args.json_out.unlink(missing_ok=True)

    repo_root = args.repo_root.resolve()
    invocation = {
        "id": uuid.uuid4().hex,
        "check_parity": args.check_parity,
        "online": args.online,
        "fail_on_drift": args.fail_on_drift,
    }
    # One snapshot: the parity decision, the derived targets and the measured digests all come from these
    # bytes, and the source binding compares the same bytes with the named commit's blobs.
    snapshot = _snapshot_inputs(repo_root)
    errors, targets = _snapshot_parity(snapshot)
    inputs = [
        {"path": rel, "sha256": hashlib.sha256(data).hexdigest() if data is not None else None}
        for rel, data in snapshot.items()
    ]
    for err in errors:
        # --online never publishes a receipt over offline pin disagreement, even without --check-parity.
        print(f"[FAIL] {err}", file=sys.stderr)
    if not errors and args.check_parity:
        print(f"CHECK_UPSTREAM_PARITY_OK=1 targets={len(targets)}")

    items = run_online_checks(targets) if args.online and not errors else []
    publishing = args.online or args.json_out is not None or args.markdown_out is not None
    if not publishing:
        return 1 if errors else 0

    try:
        # Bound after the online phase: inputs must still be the committed bytes that parity read.
        source = _source_binding(
            repo_root,
            [entry["path"] for entry in inputs],
            {entry["path"]: entry["sha256"] for entry in inputs},
            snapshot,
        )
        report = build_report(invocation, source, inputs, targets, errors, items)
        text = json.dumps(report, indent=2) + "\n"
        validate_report(json.loads(text), repo_root, invocation, targets, source)
        if args.json_out is not None:
            _publish(args.json_out, text, invocation["id"])
            if args.publish_output is not None:
                # The upload handoff names this invocation's promoted report and nothing else.
                with args.publish_output.open("a", encoding="utf-8") as fh:
                    fh.write(f"report-path={args.json_out.resolve()}\n")
                    fh.write(f"report-sha256={hashlib.sha256(text.encode('utf-8')).hexdigest()}\n")
    except (UnpublishableReport, OSError) as exc:
        print(f"[FAIL] report not published: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_UNPUBLISHABLE

    md = render_markdown(report)
    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md, encoding="utf-8")
    if args.online:
        print(md)
    if report["outcome"] == "integrity-failed":
        if report["checked_count"] == 0:
            print("[FAIL] empty upstream receipt: zero targets checked", file=sys.stderr)
        for item in report["items"]:
            if item["status"] in INTEGRITY_FAILURE_STATUSES:
                detail = "; ".join(filter(None, (item["identity_detail"], item["package_detail"])))
                print(f"[FAIL] {item['name']}: {item['status']} ({detail})", file=sys.stderr)
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
