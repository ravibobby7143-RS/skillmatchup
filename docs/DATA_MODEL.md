# Data model (SQLite, `SKILLMATCHUP_HOME/skillmatchup.db`)

Authoritative DDL: `src/skillmatchup/schema.sql`. Tables:

| Table | Purpose | Key columns |
|---|---|---|
| `skills` | Installed skills found by inventory | `id`, `name`, `path` (unique), `root`, `content_hash` (sha256 of SKILL.md bytes), `tree_hash` (sha256 over all files), `norm_hash` (whitespace/case-normalised SKILL.md), `tokens_est`, `desc_tokens_est`, `meta_source`, `meta_version`, `first_seen`, `last_seen` |
| `candidates` | Discovered public skills | `id`, `category`, `name`, `source_url` (unique), `raw_url`, `stars`, `installs`, `pushed_at`, `license`, `content_hash`, `norm_hash`, `fetched_at`, `rubric_json`, `static_score`, `blocked` |
| `provenance` | Where an installed skill came from | `skill_id`, `source_url`, `method` (lock/metadata/exact/fuzzy/user), `similarity`, `confirmed` (1 = confirmed, 0 = proposal never asked, -1 = user declined for this content), `confirmed_at`, `content_hash_at_confirm` |
| `usage` | Cache of the last transcript scan (written by `hygiene`; reports are computed from the fresh scan, the table is for inspection/debugging) | `skill_name`, `last_used`, `uses_90d` |
| `eval_runs` | Index of one row per (run, skill, task, trial), written by `eval report`; the JSON records under `evals/<cat>/runs/<run_id>/` stay the source of truth | `run_id`, `skill_ref`, `task_id`, `trial`, `passed`, `total`, `failures_json`, `tokens`, `seconds`, `status`, `output_sha256` |
| `plans` | Dry-run replace plans | `plan_id`, `created_at`, `plan_json`, `applied_at` |
| `journal` | Every apply action, for rollback | `id`, `plan_id`, `action` (quarantine/install), `skill_name`, `src_path`, `dst_path`, `tree_hash`, `created_at`, `rolled_back_at` |
| `digest_state` | Last emitted fingerprint per event key | `key`, `fingerprint`, `emitted_at` |
| `consent` | One-time consent for external services | `service`, `granted_at` |
| `folder_sources` | What each installed skill folder held when last looked at, to tell an edit from another skill and to keep its source | the folder, its source and the text of its SKILL.md |
| `trusted` | User allowlist (phase 6): one row pins one exact skill content; only `skillmatchup trust add` writes it, any byte change voids it | `tree_hash` (sha256 over all files), `source_url`, `commit_sha` (optional, 40 hex), `skill_name`, `added_at` |

Provenance confirmation is keyed on (`skill_id`, `content_hash_at_confirm`):
if the file changes, the user is asked once more; otherwise never again. Exact/fuzzy/user matches are reused
only while the content hash is unchanged (lock/metadata are re-derived on every run). A decline is stored
(`confirmed = -1`) and never re-asked for the same content.

`SKILLMATCHUP_HOME/decisions.json` holds the latest decision per (category, current, candidate), upserted by
`eval report` and read by `digest`.

Other state is in small JSON files in the same folder, readable by you only: `config.json` (settings, never a GitHub
token), `watchlist.json`, `watch-state.json` (the schedule's last run), `github_quota.json` (GitHub's limits, per login
under a short one-way mark), and what was already read per topic (`hits.json`, `tried.json`, `topics.json` and others). `find.json` is
your last goal and its results, for `--pick`.
`config.json`, `watchlist.json`, `watch.json` (your
schedule) and `decisions.json` hold what you chose or measured: deleting them loses it. The others can be deleted; SkillMatchup then reads again from the beginning. `network.log` lists its own requests.
