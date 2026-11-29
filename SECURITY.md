# Security Policy

1. Never commit `.env*`, API tokens, broker account IDs, or hardcoded user home paths.
2. All CI workflows pin external GitHub Actions to 40-char commit SHAs, declare top-level `permissions: {}`, and run `step-security/harden-runner` (`egress-policy: audit`).
3. Report vulnerabilities privately via GitHub Security Advisories once published under `<new-org>/.github`.
