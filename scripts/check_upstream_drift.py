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
receipt (ADR-0003): every target must resolve to a canonical, non-archived upstream (REST metadata) whose
reviewed tag still exists and peels to the pinned commit (anonymous `git ls-remote`); any lookup failure or
identity failure exits 3.
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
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
INTEGRITY_FAILURE_STATUSES = frozenset(
    {"lookup-failed", "archived", "non-canonical", "pin-withdrawn", "identity-mismatch"}
)


class UpstreamNotFound(LookupError):
    """The upstream API answered 404 for this path (definitive absence)."""


class UpstreamLookupError(RuntimeError):
    """The upstream API could not be reached or answered with a non-404 failure."""


PYPI_PACKAGES: dict[str, str] = {
    "ruff": "ruff",
    "ast_grep": "ast-grep-cli",
    "prek": "prek",
    "zizmor": "zizmor",
    "codebase_memory_mcp": "codebase-memory-mcp",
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

    required = [
        manifest_path,
        overlays_path,
        upstream_map_path,
        upstream_md_path,
        mise_path,
        pyproject_path,
        precommit_path,
        ci_tmpl_path,
        wf_dir / "ci.yml",
        wf_dir / "_tier0-python-gate.yml",
        wf_dir / "_tier0-web-creative-gate.yml",
        wf_dir / "_tier0-security-gate.yml",
    ]
    for req in required:
        if not req.is_file():
            errors.append(f"Missing required parity file: {req.relative_to(repo_root)}")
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
        targets[raw_key] = {
            "category": "toolchain",
            "repo": gh_repo,
            "pinned": pin,
            "pypi_package": PYPI_PACKAGES.get(norm_k, ""),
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
        for slug, rev, frozen in PRECOMMIT_PIN_RE.findall(src.read_text(encoding="utf-8")):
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
    for slug, (sha, frozen, _rel) in sorted(precommit_pins.items()):
        targets[f"pre-commit:{slug}"] = {
            "category": "pre-commit-hook",
            "repo": slug,
            "pinned": frozen,
            "expected_sha": sha,
            "pypi_package": "",
        }

    # 5. UPSTREAM.md <-> upstream-map.toml / pinned_toolchain & workflow SHAs
    md_rows = _parse_upstream_md(upstream_md_path, errors)
    md_tool_map = {
        "astral-sh/ruff": ("ruff", f"v{pinned_norm.get('ruff', '').lstrip('v')}"),
        "ast-grep/ast-grep": ("ast_grep", pinned_norm.get("ast_grep", "")),
        "j178/prek": ("prek", pinned_norm.get("prek", "")),
        "stablyai/orca": ("orca", pinned_norm.get("orca", "")),
        "DeusData/codebase-memory-mcp": ("codebase_memory_mcp", pinned_norm.get("codebase_memory_mcp", "")),
        "xerj-org/xerj": ("xerj", pinned_norm.get("xerj", "")),
    }
    for md_comp, (norm_k, expected_pin) in md_tool_map.items():
        if md_comp not in md_rows:
            errors.append(f"UPSTREAM.md missing component {md_comp!r}")
        elif md_rows[md_comp]["pin"] != expected_pin:
            errors.append(
                f"UPSTREAM.md {md_comp} pin={md_rows[md_comp]['pin']!r} != {expected_pin!r} ({norm_k})"
            )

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
            targets[comp] = {
                "category": "github-action",
                "repo": row["repo"],
                "pinned": m_tag.group(1) if m_tag else row["pin"],
                "expected_sha": row["pin"].lower(),
                "pypi_package": "",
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


def _verify_pin(repo: str, pinned: str, expected_sha: str | None) -> dict[str, str]:
    """Verify canonical, non-archived upstream and that the reviewed tag still resolves to the pin."""
    try:
        meta = _api_get(f"repos/{repo}")
        if not isinstance(meta, dict):
            raise UpstreamLookupError(f"repos/{repo}: unexpected payload")
        if meta.get("archived") or meta.get("disabled"):
            return {"failure": "archived", "detail": "upstream repository is archived or disabled"}
        full_name = str(meta.get("full_name") or "")
        if full_name.lower() != repo.lower() or meta.get("fork"):
            return {
                "failure": "non-canonical",
                "detail": f"pinned {repo} resolves to {full_name or '?'} (fork={bool(meta.get('fork'))})",
            }
        candidates = [pinned] if pinned.startswith("v") else [pinned, f"v{pinned}"]
        resolved = _ls_remote_tags(repo, candidates)
        tag = next((c for c in candidates if c in resolved), None)
        if tag is None:
            return {"failure": "pin-withdrawn", "detail": f"tag {'/'.join(candidates)} not found upstream"}
        commit = resolved[tag]
        if not SHA40_RE.fullmatch(commit):
            return {"failure": "lookup-failed", "detail": f"tag {tag} did not resolve to a 40-char commit"}
        if expected_sha and commit != expected_sha.lower():
            return {
                "failure": "identity-mismatch",
                "detail": f"tag {tag} -> {commit[:12]} != pinned {expected_sha[:12]}",
                "verified_tag": tag,
                "resolved_commit": commit,
            }
        return {
            "failure": "",
            "detail": f"tag {tag} -> {commit[:12]}",
            "verified_tag": tag,
            "resolved_commit": commit,
        }
    except UpstreamNotFound as exc:
        return {"failure": "lookup-failed", "detail": f"not found: {exc}"}
    except UpstreamLookupError as exc:
        return {"failure": "lookup-failed", "detail": str(exc)}


def _query_pypi(pkg: str) -> str:
    try:
        data = _https_get_json(f"https://pypi.org/pypi/{pkg}/json")
        if isinstance(data, dict):
            info = data.get("info", {})
            if isinstance(info, dict):
                ver = str(info.get("version", "")).strip()
                if ver:
                    return ver
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError, ValueError):
        pass
    return "unknown"


def _normalize_tag(tag: str) -> str:
    t = tag.strip()
    if "@" in t and not t.startswith("v"):
        t = t.rsplit("@", 1)[-1]
    for prefix in ("rust-v", "py-v", "py-", "v"):
        if t.startswith(prefix):
            t = t[len(prefix) :]
            break
    return t


def _source_commit(repo_root: Path) -> str:
    env_sha = os.environ.get("GITHUB_SHA", "").strip()
    if SHA40_RE.fullmatch(env_sha):
        return env_sha.lower()
    git_bin = shutil.which("git")
    if git_bin:
        proc = subprocess.run(
            [git_bin, "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and SHA40_RE.fullmatch(proc.stdout.strip()):
            return proc.stdout.strip().lower()
    return "unknown"


def run_online_checks(targets: dict[str, dict[str, Any]], repo_root: Path) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for key in sorted(targets.keys()):
        entry = targets[key]
        repo = str(entry.get("repo", "")).strip()
        pinned = str(entry.get("pinned", "")).strip()
        pypi_pkg = str(entry.get("pypi_package", "")).strip()
        expected_sha = entry.get("expected_sha") or None

        identity = (
            _verify_pin(repo, pinned, expected_sha)
            if repo
            else {"failure": "lookup-failed", "detail": "no upstream repository declared"}
        )
        latest_github, published_at = _query_github(repo, pinned) if repo else ("unknown", "")
        latest_pypi = _query_pypi(pypi_pkg) if pypi_pkg else ""

        norm_pinned = pinned.lstrip("v")
        latest_val: str | None = None
        if pypi_pkg and latest_pypi and latest_pypi != "unknown":
            latest_val = latest_pypi
        elif latest_github and latest_github != "unknown":
            latest_val = _normalize_tag(latest_github)

        if identity["failure"]:
            status = identity["failure"]
        elif latest_val is None:
            status = "lookup-failed"
        elif latest_val != norm_pinned:
            status = "drift-available"
        else:
            status = "current"

        items.append(
            {
                "name": key,
                "category": entry.get("category", ""),
                "repo": repo,
                "pypi_package": pypi_pkg or None,
                "pinned": pinned,
                "expected_sha": expected_sha,
                "verified_tag": identity.get("verified_tag"),
                "resolved_commit": identity.get("resolved_commit"),
                "identity_detail": identity["detail"],
                "latest_github": latest_github,
                "latest_pypi": latest_pypi or None,
                "published_at": published_at,
                "status": status,
            }
        )

    integrity_failed = sum(1 for r in items if r["status"] in INTEGRITY_FAILURE_STATUSES)
    return {
        "schema": "studio.upstream-drift.v2",
        "source_commit": _source_commit(repo_root),
        "generated_at_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "checked_count": len(items),
        "verified_count": len(items) - integrity_failed,
        "current_count": sum(1 for r in items if r["status"] == "current"),
        "drift_count": sum(1 for r in items if r["status"] == "drift-available"),
        "lookup_failed_count": sum(1 for r in items if r["status"] == "lookup-failed"),
        "integrity_failed_count": integrity_failed,
        "items": items,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "### Studio Org Weekly Upstream Release Drift Report",
        "",
        f"- Checked: `{report['checked_count']}` | Current: `{report['current_count']}` | "
        f"Drift Available: `{report['drift_count']}` | "
        f"Lookup Failed: `{report['lookup_failed_count']}` | "
        f"Identity Verified: `{report['verified_count']}/{report['checked_count']}`",
        f"- Source commit: `{report['source_commit']}` | Generated: `{report['generated_at_utc']}`",
        "",
        "| Component | Category | Pinned | Pin Identity | GitHub Latest | PyPI Latest | Status |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in report["items"]:
        lines.append(
            f"| `{item['name']}` | `{item['category']}` | `{item['pinned']}` | `{item['identity_detail']}` | "
            f"`{item['latest_github']}` | `{item['latest_pypi'] or '-'}` | `{item['status']}` |"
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
    args = parser.parse_args(argv)

    if not args.check_parity and not args.online:
        args.check_parity = True

    repo_root = args.repo_root.resolve()
    errors, targets = check_parity(repo_root)
    if args.check_parity:
        if errors:
            for err in errors:
                print(f"[FAIL] {err}", file=sys.stderr)
            return 1
        print(f"CHECK_UPSTREAM_PARITY_OK=1 targets={len(targets)}")

    if args.online:
        if errors:
            # Never publish a drift receipt for a control plane whose offline pins disagree (ADR-0003).
            for err in errors:
                print(f"[FAIL] {err}", file=sys.stderr)
            return 1
        report = run_online_checks(targets, repo_root)
        if args.json_out is not None:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        md = render_markdown(report)
        if args.markdown_out is not None:
            args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_out.write_text(md, encoding="utf-8")
        print(md)
        failed = [i for i in report["items"] if i["status"] in INTEGRITY_FAILURE_STATUSES]
        if report["checked_count"] == 0 or failed:
            if report["checked_count"] == 0:
                print("[FAIL] empty upstream receipt: zero targets checked", file=sys.stderr)
            for item in failed:
                print(f"[FAIL] {item['name']}: {item['status']} ({item['identity_detail']})", file=sys.stderr)
            return 3
        if args.fail_on_drift and report["drift_count"] > 0:
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
