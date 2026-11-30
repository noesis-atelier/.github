#!/usr/bin/env python3
"""Offline parity & online upstream drift auditor for noesis-atelier/.github.

Pure Python 3.13 stdlib (zero third-party imports, zero shell=True, zero trading/broker symbols).
Verifies 1:1 parity across:
  - STUDIO_ORG_MANIFEST.json["pinned_toolchain"] <-> upstream-map.toml [toolchain]
  - mise.toml [tools] (major.minor) <-> pinned_toolchain
  - pyproject.toml [dependency-groups].dev <-> pinned_toolchain
  - .pre-commit-config.yaml frozen versions <-> pinned_toolchain
  - UPSTREAM.md tool pins & 40-char workflow SHAs <-> .github/workflows/*.yml & templates
  - STARRED_DOMAIN_OVERLAYS.json SPDX allowlist <-> scaffold_tier0_repo.OSI_ALLOWLIST

Optionally queries live GitHub Releases/Tags and PyPI JSON API (--online).
"""

from __future__ import annotations

import argparse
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


def _major_minor(ver: str) -> str:
    parts = ver.lstrip("v").split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else ver.lstrip("v")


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

    # 2. mise.toml [tools] (major.minor) <-> pinned_toolchain
    mise_tools = mise_cfg.get("tools", {})
    for tool_name, tool_ver in sorted(mise_tools.items()):
        if tool_name == "python":
            continue
        norm_k = _norm_key(tool_name)
        if norm_k not in pinned_norm:
            errors.append(f"mise.toml tool {tool_name!r} missing from pinned_toolchain")
            continue
        expected_mm = _major_minor(pinned_norm[norm_k])
        if str(tool_ver).strip() != expected_mm:
            errors.append(
                f"mise.toml {tool_name}={tool_ver!r} != pinned_toolchain major.minor {expected_mm!r}"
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
            targets[comp] = {
                "category": "github-action",
                "repo": row["repo"],
                "pinned": m_tag.group(1) if m_tag else row["pin"],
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


def _query_github(repo: str, pinned: str, gh_bin: str | None) -> tuple[str, str]:
    is_prerelease = bool(PRERELEASE_RE.search(pinned))
    if gh_bin:
        try:
            endpoint = (
                f"repos/{repo}/releases?per_page=1" if is_prerelease else f"repos/{repo}/releases/latest"
            )
            jq_expr = (
                ".[0] | [.tag_name, .published_at] | @tsv"
                if is_prerelease
                else "[.tag_name, .published_at] | @tsv"
            )
            proc = subprocess.run(
                [gh_bin, "api", endpoint, "--jq", jq_expr],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip() and not proc.stdout.strip().startswith("null"):
                parts = proc.stdout.strip().split("\t")
                return parts[0], parts[1] if len(parts) > 1 else ""
            if not is_prerelease:
                pre_proc = subprocess.run(
                    [
                        gh_bin,
                        "api",
                        f"repos/{repo}/releases?per_page=1",
                        "--jq",
                        ".[0] | [.tag_name, .published_at] | @tsv",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                if (
                    pre_proc.returncode == 0
                    and pre_proc.stdout.strip()
                    and not pre_proc.stdout.strip().startswith("null")
                ):
                    parts = pre_proc.stdout.strip().split("\t")
                    return parts[0], parts[1] if len(parts) > 1 else ""
            tag_proc = subprocess.run(
                [gh_bin, "api", f"repos/{repo}/tags?per_page=1", "--jq", ".[0].name"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if tag_proc.returncode == 0 and tag_proc.stdout.strip():
                return tag_proc.stdout.strip(), ""
        except (subprocess.TimeoutExpired, OSError):
            pass

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    urls = (
        [
            f"https://api.github.com/repos/{repo}/releases?per_page=1",
            f"https://api.github.com/repos/{repo}/tags?per_page=1",
        ]
        if is_prerelease
        else [
            f"https://api.github.com/repos/{repo}/releases/latest",
            f"https://api.github.com/repos/{repo}/releases?per_page=1",
            f"https://api.github.com/repos/{repo}/tags?per_page=1",
        ]
    )
    for url in urls:
        try:
            data = _https_get_json(url, headers=headers)
        except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError, ValueError):
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict):
            tag = str(data[0].get("tag_name") or data[0].get("name") or "")
            pub = str(data[0].get("published_at") or "")
            if tag:
                return tag, pub
        elif isinstance(data, dict):
            tag = str(data.get("tag_name") or data.get("name") or "")
            pub = str(data.get("published_at") or "")
            if tag:
                return tag, pub
    return "unknown", ""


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


def run_online_checks(targets: dict[str, dict[str, Any]]) -> dict[str, Any]:
    gh_bin = shutil.which("gh")
    items: list[dict[str, Any]] = []
    for key in sorted(targets.keys()):
        entry = targets[key]
        repo = str(entry.get("repo", "")).strip()
        pinned = str(entry.get("pinned", "")).strip()
        pypi_pkg = str(entry.get("pypi_package", "")).strip()

        latest_github, published_at = _query_github(repo, pinned, gh_bin) if repo else ("unknown", "")
        latest_pypi = _query_pypi(pypi_pkg) if pypi_pkg else ""

        norm_pinned = pinned.lstrip("v")
        latest_val: str | None = None
        if pypi_pkg and latest_pypi and latest_pypi != "unknown":
            latest_val = latest_pypi
        elif latest_github and latest_github != "unknown":
            latest_val = _normalize_tag(latest_github)

        if latest_val is None:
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
                "latest_github": latest_github,
                "latest_pypi": latest_pypi or None,
                "published_at": published_at,
                "status": status,
            }
        )

    return {
        "schema": "studio.upstream-drift.v1",
        "checked_count": len(items),
        "current_count": sum(1 for r in items if r["status"] == "current"),
        "drift_count": sum(1 for r in items if r["status"] == "drift-available"),
        "lookup_failed_count": sum(1 for r in items if r["status"] == "lookup-failed"),
        "items": items,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "### Studio Org Weekly Upstream Release Drift Report",
        "",
        f"- Checked: `{report['checked_count']}` | Current: `{report['current_count']}` | "
        f"Drift Available: `{report['drift_count']}` | "
        f"Lookup Failed: `{report['lookup_failed_count']}`",
        "",
        "| Component | Category | Pinned | GitHub Latest | PyPI Latest | Status |",
        "|---|---|---|---|---|---|",
    ]
    for item in report["items"]:
        lines.append(
            f"| `{item['name']}` | `{item['category']}` | `{item['pinned']}` | "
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
        if errors and not targets:
            for err in errors:
                print(f"[FAIL] {err}", file=sys.stderr)
            return 1
        report = run_online_checks(targets)
        if args.json_out is not None:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        md = render_markdown(report)
        if args.markdown_out is not None:
            args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_out.write_text(md, encoding="utf-8")
        print(md)
        if args.fail_on_drift and report["drift_count"] > 0:
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
