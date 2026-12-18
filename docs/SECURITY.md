# Security

How TraceForge protects its users, what it does not protect against, and how to check a
deployment. The controls added in Phase 3 (approvals, tool permissions, prompt-injection
scanning, sessions, the vault and the audit trail) are described in detail in
[CONTROL_AND_SECURITY.md](CONTROL_AND_SECURITY.md); this page adds the production view.

## What is protected, and how

| Risk | Control |
| --- | --- |
| An agent acts in the user's name without asking | Every external action (sending email, publishing a video) is a tool with `external` permission and always waits for the user's approval of the exact payload. Sending and publishing are also switched off for the whole deployment by default. |
| Runaway spending | Paid calls need the deployment switch **and** the user's own budget switch; the budget guard reserves cost before each call and blocks over-limit calls. A global stop halts all agents. |
| Instructions hidden in web pages, papers, email or search results | Tool output is marked untrusted, scanned for injection patterns, wrapped as data in prompts, and flagged in the run's security log. Agents only reach the tools they are assigned. |
| Leaked credentials | Provider keys live in server settings; per-user credentials (SMTP, YouTube token, API keys) are encrypted in the vault with Fernet. None is ever put in a prompt, an API response, a log line, telemetry or the dashboard bundle. Tool arguments are redacted in the audit log. |
| Account takeover | Argon2 password hashing, short-lived access tokens (15 min), rotating refresh tokens in an HttpOnly SameSite=Strict cookie with reuse detection, sign-in rate limits per IP and per email address. |
| Cross-user access | Every query is scoped to the signed-in user; media files are served only through signed links bound to one file and one owner. Tests cover isolation for each feature. |
| Browser attacks | The API sends `default-src 'none'` CSP, `nosniff`, `DENY` framing, no-referrer and no-store; the dashboard is served with a strict CSP (`script-src 'self'`, no inline script). HSTS in production. |
| Spoofed client addresses | `X-Forwarded-For` is only used when `TRACEFORGE_TRUST_PROXY_HEADERS=true`, and then only the entries written by your own proxies (`TRACEFORGE_PROXY_HOPS`), never the client's. |
| Log injection | Caller-supplied request ids are kept only when short and plain. Logs are JSON. |
| Unsafe production settings | The API and workers refuse to start in production with a missing or weak signing key, no vault key, the development database password, insecure CORS or cookies, or http URLs (see DEPLOYMENT.md). |
| Vulnerable dependencies | Locked dependencies with hashes; weekly Dependabot PRs; CI audits Python (`pip-audit`) and npm packages, scans the git history for secrets (gitleaks) and scans the backend image (Trivy). |
| Container escape and tampering | Non-root users, read-only root filesystems, all capabilities dropped, `no-new-privileges`; the database is not published on any port. |
| Risky code patterns | `ruff` runs the bandit security rules (`S`) on every change. Subprocesses (ffmpeg) are called with argument lists and never through a shell. |

## Known limits

- **Rate limits are per process.** With several API containers each one counts separately.
  Put a shared limit in front (the reverse proxy or a Redis-backed limiter) before scaling the
  API out.
- **Prompt-injection scanning is pattern based.** It catches common attacks and flags them; it
  cannot catch everything. That is why external actions still need a human approval.
- **Roles are admin and member only.** There is no finer access control between users of one
  deployment; each user only sees their own data.
- **Single-server media storage.** Media files sit on a Docker volume. Back them up
  (OPERATIONS.md).
- **No web application firewall or DDoS protection** is included. Use your host's or a CDN's
  if the site is public.
- Docker images were not built in the development environment, so the Trivy scan has only run
  where CI runs it. The runtime image applies Debian security updates at build time and drops
  pip. `trivy-secret.yaml` allows one false positive: example text in the Anthropic SDK's
  docstrings that looks like a cloud key.

## Checklist before going live

1. All values marked REQUIRED in `deploy/.env.production` are set, and the file is `chmod 600`
   and not committed.
2. `python -m app.core.preflight` reports `ready` with no `FAIL` lines.
3. Registration is turned off after your account exists (`TRACEFORGE_ALLOW_REGISTRATION=false`).
4. Paid calls, email sending and YouTube publishing are on only if you decided to turn them on.
5. The GitHub `production` environment has required reviewers if the deploy job is enabled.
6. Backups run nightly and are copied off the server; one restore has been tested.
7. The Security workflow is green.

## Reporting a problem

If you find a security problem, please do not open a public issue. Contact the repository owner
privately (GitHub's "Report a vulnerability" under the Security tab, once private vulnerability
reporting is turned on in the repository settings).
