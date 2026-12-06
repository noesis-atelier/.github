"""Scoped TOML-semantic regression controls for retiring Codex project fast_mode opt-in."""

from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile
import tomllib
import unittest
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import scaffold_tier0_repo as scaffold  # noqa: E402

EXPECTED_MODEL = "gpt-6.2-astra"
EXPECTED_REASONING_EFFORT = "xhigh"
EXPECTED_SANDBOX_MODE = "workspace-write"
EXPECTED_FEATURES = {
    "multi_agent_v2": True,
    "memories": True,
}
EXPECTED_MCP_SERVERS = {
    "codebase-memory": {
        "command": "codebase-memory-mcp",
        "args": [],
    },
    "xerj": {
        "command": "xerj",
        "args": ["mcp"],
        "env": {
            "XERJ_URL": "http://127.0.0.1:9200",
            "XERJ_DISABLE_FEEDBACK": "true",
        },
    },
}


def _find_key_paths(node: Any, target_key: str, prefix: str = "") -> list[str]:
    """Return dotted paths for any occurrence of target_key in a parsed TOML mapping."""
    hits: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            dotted = f"{prefix}.{key}" if prefix else str(key)
            if key == target_key:
                hits.append(dotted)
            hits.extend(_find_key_paths(value, target_key, dotted))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            hits.extend(_find_key_paths(item, target_key, f"{prefix}[{idx}]"))
    return hits


class TestCodexFastModePolicy(unittest.TestCase):
    """Verify .codex/config.toml and scaffolded outputs inherit native user fast_mode."""

    def _assert_codex_config_inherits_native_fast_mode(self, config_path: pathlib.Path) -> dict[str, Any]:
        self.assertTrue(config_path.is_file(), f"Missing Codex config: {config_path}")
        parsed = tomllib.loads(config_path.read_text(encoding="utf-8"))

        fast_mode_paths = _find_key_paths(parsed, "fast_mode")
        self.assertEqual(
            fast_mode_paths,
            [],
            f"{config_path.name} must omit fast_mode to inherit the user's native setting: {fast_mode_paths}",
        )
        self.assertEqual(parsed.get("model"), EXPECTED_MODEL)
        self.assertEqual(parsed.get("model_reasoning_effort"), EXPECTED_REASONING_EFFORT)
        self.assertEqual(parsed.get("sandbox_mode"), EXPECTED_SANDBOX_MODE)

        features = parsed.get("features")
        self.assertIsInstance(features, dict)
        self.assertNotIn("fast_mode", features)
        self.assertEqual(features, EXPECTED_FEATURES)
        self.assertEqual(parsed.get("mcp_servers"), EXPECTED_MCP_SERVERS)
        return parsed

    def _assert_no_toml_sets_fast_mode(self, root_dir: pathlib.Path) -> None:
        toml_files = sorted(root_dir.rglob("*.toml"))
        self.assertTrue(toml_files, f"Expected at least one TOML file under {root_dir}")
        for toml_path in toml_files:
            parsed = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            hits = _find_key_paths(parsed, "fast_mode")
            self.assertEqual(
                hits,
                [],
                f"Unexpected fast_mode key in {toml_path.relative_to(root_dir)}: {hits}",
            )

    def test_project_codex_config_retires_fast_mode_and_preserves_unrelated_settings(self) -> None:
        self._assert_codex_config_inherits_native_fast_mode(ROOT / ".codex" / "config.toml")

    def test_all_supported_scaffold_profiles_omit_fast_mode_and_preserve_features(self) -> None:
        self.assertEqual(scaffold.HARNESS_PROFILES, ("light", "standard", "advanced"))
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            for profile in scaffold.HARNESS_PROFILES:
                with self.subTest(profile=profile):
                    target = tmp_path / f"profile-{profile}"
                    scaffold.scaffold_project(
                        name=f"demo-{profile}",
                        overlay_id="personal-utilities",
                        output_dir=target,
                        profile=profile,
                    )
                    codex_config = target / ".codex" / "config.toml"
                    if profile in ("light", "standard"):
                        self.assertFalse(
                            (target / ".codex").exists(),
                            f".codex must not be generated for {profile} profile",
                        )
                        self.assertFalse(codex_config.exists())
                    else:
                        self._assert_codex_config_inherits_native_fast_mode(codex_config)
                    self._assert_no_toml_sets_fast_mode(target)

    def test_sync_workers_retires_existing_fast_mode_and_matches_project_config(self) -> None:
        manifest = scaffold.load_json(ROOT / "STUDIO_ORG_MANIFEST.json")
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "sync-target"
            shutil.copytree(ROOT / ".claude" / "agents", target / ".claude" / "agents")
            stale_codex = target / ".codex" / "config.toml"
            stale_codex.parent.mkdir(parents=True, exist_ok=True)
            stale_codex.write_text(
                "[features]\nfast_mode = true\nmulti_agent_v2 = true\nmemories = true\n",
                encoding="utf-8",
            )

            scaffold.sync_runtime_workers_and_mcp(target, manifest)

            synced = self._assert_codex_config_inherits_native_fast_mode(stale_codex)
            project = self._assert_codex_config_inherits_native_fast_mode(ROOT / ".codex" / "config.toml")
            self.assertEqual(synced, project)


if __name__ == "__main__":
    unittest.main()
