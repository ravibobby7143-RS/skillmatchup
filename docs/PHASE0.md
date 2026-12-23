# Phase 0 — existing tools (verified 2026-12-20)

| Tool | Verified facts | Link |
|---|---|---|
| `vercel-labs/skills` (npm `skills` 1.11.0) | `add/find/install/sync/list --json/check/update/remove`. `check` exits 1 on updates. Project lock `skills-lock.json` v2: `{version, skills: {name: {source, sourceType, computedHash, sourceUrl?, ref?, commit?, skillPath?, skillName?, version?...}}}`. Global lock `~/.agents/.skill-lock.json` v3 (`skillFolderHash`, `installedAt`, `updatedAt`). Sends telemetry by default (`DISABLE_TELEMETRY=1`). | https://github.com/vercel-labs/skills |
| skills.sh search API | `GET https://skills.sh/api/search?q=<term>` → `{skills:[{id, source, skillId, name, installs}]}`. No stars/dates/licence. Fuzzy (noisy: "excel" matches "excellence"); index can be stale (lists skills whose files 404). | https://skills.sh |
| `skills-check` (npm 1.2.1) | "npm outdated for skill knowledge" — staleness vs npm versions. | https://github.com/voodootikigod/skills-check |
| `skill-check` (npm 1.2.0) | Linter for skill files (NOT staleness — brief corrected). | https://github.com/thedaviddias/skill-check |
| `skill-drift` | Stale skills from git history. | https://github.com/coskunarif/skill-drift |
| SkillSync desktop | **EXISTS** (corrected in loop 4 — the earlier "UNVERIFIED / no such app found" was wrong; the product owner pointed to the repo and its page was read on 2026-12-20). Tauri v2 / Rust desktop app, MIT. README: scans agent skill folders (`~/.claude/skills`, `~/.agents/skills`, Cursor, Codex, Gemini), GitHub upstream tracking (release redirects / Atom feeds), a pre-update `.tar.gz` snapshot per update in `~/.skillsync/backups/` and point-in-time rollback. Claims are from its README; its code was not audited. SkillMatchup does not duplicate it: no upstream sync, no GUI; our quarantine only makes *our own* replace reversible. | https://github.com/tomaszboloz/SkillSync |
| agent-skill-eval | Evaluates a single skill via Claude Code/Codex; no competing-skill comparison found. | https://github.com/tardigrde/agent-skill-eval |
| Tessl registry | Per-skill quality scores; method UNVERIFIED. | https://tessl.io/registry |

**Gap confirmed:** no tool found that ranks *replacement* candidates by a
published rubric, runs head-to-head evals current-vs-candidate, and blocks a
replace on a capability gap. SkillMatchup builds only that, and reads
`skills-lock.json` / `.skill-lock.json` / `metadata.source` for provenance.

## Excel candidates found (real, public)

| Skill | Stars | Last commit (path) | Licence | Scripts |
|---|---|---|---|---|
| anthropics/skills `skills/xlsx` (installed baseline) | 210k | 2026-12-17 (repo) | skill LICENSE.txt | yes |
| paulrberg/agent-skills `skills/spreadsheets` | 108 | 2026-12-14 | MIT | yes |
| daymade/claude-code-skills `daymade-docs/excel-automation` | 1,575 | 2026-10-13 | MIT | yes |
| davila7/claude-code-templates `.../excel-analysis` | 35k | 2026-10-24 | MIT | no |
| claude-office-skills/skills `excel-automation` | 625 | 2026-01-30 | MIT | no |
