# Security Policy

## Reporting a vulnerability

**Do not open a public issue.** Report privately to the maintainer
(`ivanmang`) — via email if you have it, or a private GitHub Security Advisory
(**Security → Report a vulnerability** on the repo).

Please include: a description, steps to reproduce, affected component
(harness / MCP server / a specific skill / CI workflows), and any suggested fix.
You'll get an acknowledgement, and a fix + disclosure once confirmed.

## Scope

- The harness CLI, `skill_foundry/` package, MCP server, and CI workflows.
- Credential handling (tokens, deploy keys) and the `promote` no-secrets gate.
- Anything that could let a promotion bypass the add-only / size / spec / LLM-judge gates.

## Out of scope

- Functional bugs in the bundled skill corpus (`.claude/skills/`) are content
  from imported skills and illustrative examples; report those against the
  relevant upstream. Credentials committed in that tree are in scope.

## Credential hygiene

- Tokens (`GH_TOKEN` for this repo; `GITCODE_TOKEN`/`GITLAB_TOKEN` only for
  external non-GitHub-origin repos) and the mirror deploy key
  belong in the gitignored `env.sh` / GitHub Actions secrets — **never committed**.
- The `promote`/`promote-skill` no-secrets gate rejects committed credentials.
- gitleaks (`.github/workflows/secret-scan.yml`) scans the skill corpus under
  `.claude/skills/`. The allowlist is only the detector source
  (`skill_foundry/lib/gates.py`) and demo fixtures.
- The CI mirror uses a dedicated SSH deploy key (`GITCODE_DEPLOY_KEY`), never a
  personal account key.
