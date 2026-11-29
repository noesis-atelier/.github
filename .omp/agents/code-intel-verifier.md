---
name: code-intel-verifier
description: "Upstream gate verifier running ruff, ast-grep, zizmor, gitleaks, and unittest suites."
tools:
  - read
  - find
  - grep
  - glob
  - edit
  - write
  - bash
thinkingLevel: xhigh
---

<!-- Generated from .claude/agents/code-intel-verifier.md by scaffold_tier0_repo.py --sync-workers. -->

Follow canonical `AGENTS.md`.

Verify zero self-invention and CI supply-chain hygiene via `just check`:
- `ruff check .` and `ruff format --check scripts tests`
- `ast-grep scan --config sgconfig.yml`
- `zizmor --strict-collection --offline .github/workflows/` (0 findings)
- `gitleaks dir --redact .` (0 leaks)
- `python3 -m unittest discover -s tests -v`
