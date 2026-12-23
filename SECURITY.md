# Security policy

SkillMatchup reads your installed agent skills, downloads candidate skills, and (only when you ask) runs them in
live evals. Its safety rails are described in [docs/SAFETY.md](docs/SAFETY.md) and in
[docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Reporting a vulnerability

Please report privately, not in a public issue:

- On GitHub, use **Security → Report a vulnerability** (private vulnerability reporting) on this repository.
- Include the version or commit, your OS, exact steps or a proof of concept, and what you expected to happen.

You should get an acknowledgement within 7 days. Please give us a reasonable time to fix the problem before you
disclose it. There is no bug bounty.

## Supported versions

Only the latest commit on the default branch (0.1.x) gets security fixes.

## In scope

- Escaping the macOS live-eval sandbox (network, home folder, keychain, writes outside the temp work dir).
- Running or installing a skill you have not pinned with `trust add`, or a pin that survives a byte change.
- Any path that deletes, overwrites or moves a user skill other than the documented quarantine `apply`, or a
  `rollback` that does not restore the original bytes.
- Moving or writing app-managed skill folders (plugins, desktop-app and synced skills).
- Shell injection through a printed command, or terminal-escape injection through a skill name, path or URL.
- Network use without the per-service consent, or data sent to a service other than the one named in the notice.
- Leaking secrets or personal paths into reports, digests or recorded evidence.

## Out of scope (known, documented limits)

- Evading the **advisory** static scan. It is a heuristic and is documented as such; a clean scan never allows
  anything on its own. Reports of a specific bypass are still welcome and are treated as low severity.
- What a skill does after you reviewed and pinned it, and anything the `claude` CLI itself does outside the
  sandbox (it needs your login and the network).
- Live evals on non-macOS systems, where pinned skills run unsandboxed by design (labelled
  `trusted-unsandboxed`).
- Vulnerabilities in third-party skills; report those to their authors.
