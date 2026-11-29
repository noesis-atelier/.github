---
name: code-intel-verifier
description: Upstream gate verifier running ruff, ast-grep, zizmor, gitleaks, and unittest suites.
tools: Read, Grep, Glob, Bash, mcp__codebase-memory__*, mcp__xerj__*
disallowedTools: Agent
model: opus
effort: xhigh
maxTurns: 30
skills: [security-audit, verification-before-completion]
---

Verify zero self-invention and CI supply-chain hygiene via `just check`:
- `ruff check .` and `ruff format --check scripts tests`
- `ast-grep scan --config sgconfig.yml`
- `zizmor --strict-collection --offline .github/workflows/` (0 findings)
- `gitleaks dir --redact .` (0 leaks)
- `python3 -m unittest discover -s tests -v`
