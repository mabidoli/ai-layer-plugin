# ai-layer plugin

A Claude Code plugin that packages the most useful parts of the Agentic Coding Course's AI layer, with the defects
found in review fixed, so the same skills and hook can be installed on every machine.

**Private.** The content is under the course's proprietary licence (`LICENSE`, `NOTICE.md`). Keep the repository
private and install it only on your own machines.

## Install

Prerequisites: Claude Code, `git`, and `uv` (the hook runs through `uv`; without it the guard does nothing).

From the private GitHub repo (the machine must be signed in to GitHub with access to it: `gh auth login`, or an
SSH key on the account):

```bash
claude plugin marketplace add mabidoli/ai-layer-plugin
claude plugin install ai-layer@ai-layer-private
```

No clone is needed; Claude Code fetches the repo itself. From a local copy instead:

```bash
claude plugin marketplace add /path/to/ai-layer-plugin
claude plugin install ai-layer@ai-layer-private
```

Update after a change: bump `version` in `plugins/ai-layer/.claude-plugin/plugin.json`, commit, then on each machine
`claude plugin marketplace update ai-layer-private`.

Skills are namespaced: `/ai-layer:piv-commit`, `/ai-layer:prime-codebase`, and so on.

## What is in it

| Area | Skills |
|---|---|
| Orient | `prime-codebase` |
| Decide what to build | `plan-create-prd`, `plan-architecture`, `piv-slice-epic` |
| The loop | `piv-plan-implementation`, `piv-implement`, `piv-validate`, `piv-commit`, `piv-create-pr` |
| Review | `piv-review-changes`, `piv-review-pr`, `piv-fix-review-findings` |
| Issues | `piv-investigate-issue`, `piv-implement-issue` |
| Rules | `rules-create-global`, `rules-check-drift` |
| The layer itself | `skills-create`, `hooks-create`, `ai-layer-review`, `opportunity-scan` |
| Parallel work | `worktree-create`, `worktree-merge` |

Agents: `code-reviewer`, `codebase-analyst`, `research-agent` (all read-only except `research-agent`, which can run
shell commands and search the web).

Hook: a `PreToolUse` secrets guard (`hooks/guard.py`), on by default once the plugin is enabled.

## The guard

It blocks:

- reading a `.env` file or a credential file (ssh keys, `.pem`, `.aws/credentials`, `.netrc`), through Read, Grep or
  a shell command;
- writing a `.env` file, or writing content that contains a secret (known token shapes, or a `*KEY/SECRET/TOKEN/
  PASSWORD` name assigned a long mixed value);
- a `git commit` whose staged changes, `-a` changes or message add a secret;
- `rm -rf` aimed at `/`, `~`, `.`, `..`, `*` or a top-level system directory. An ordinary `rm -rf node_modules` is
  allowed.

Templates (`.env.example`, `.env.sample`, `.env.template`) are always allowed.

It is a speed bump, not a sandbox. It does not stop an agent writing a script that reads a secret and running it,
and it does not see untracked files that are added and committed in one command. If the guard crashes it allows the
call; set `AI_LAYER_GUARD_STRICT=1` to block instead. `AI_LAYER_GUARD=off` turns it off for a shell.

Tests: `uv run --isolated --with pytest python -m pytest tests -q`

## Per-project files the skills read

None are required. Each is read when it exists in the project:

- `.claude/references/validation.md` — the exact check commands for `piv-validate` (otherwise it discovers them
  from CI and the manifests, and reports `UNCONFIGURED` if it finds none)
- `.claude/references/conventions.md` — commit and PR format for `piv-commit` and `piv-create-pr`
- `.claude/references/engineering.md` and `direction.md` — what code is judged against, and what the project is not

Artifacts the skills write into a project: `.claude/plans/`, `.claude/reports/`, `.claude/code-reviews/`,
`docs/issues/`, `docs/tickets/`. Decide per project whether those are committed or gitignored.

## What changed from the course version

- `piv-validate` no longer ships as a template with placeholders. It reads the project's commands or discovers
  them, and never reports PASS when nothing ran.
- `piv-commit` stages explicit paths, leaves out secrets and run artifacts, and prints the staged list.
- `piv-implement` accepts the uncommitted plan file on the base branch, stops after three failed attempts on a
  check, and no longer edits its report after committing.
- `piv-review-pr` finds the implementation report by slug, and the `code-reviewer` agent returns findings instead
  of being asked to save a file it cannot write.
- `piv-review-changes` is limited to read-only git commands.
- `piv-fix-review-findings` pushes only on a green validation, asks before creating tracker issues, and stops
  after two rounds.
- `piv-investigate-issue` asks before commenting on the issue.
- `piv-implement-issue` stops on a low-confidence diagnosis, requires a regression test that failed before the fix,
  commits through `piv-commit`, and no longer relabels or closes issues. Its Python-only tool allowlist is gone.
- `piv-slice-epic` writes the breakdown locally first and asks before creating tickets.
- `worktree-create` checks that `worktrees/` is gitignored before copying secrets into it.
- `worktree-merge` requires a clean tree and asks before moving the original branch.
- `rules-create-global` never overwrites an existing rules file without a yes, and carries its own template.
- `rules-check-drift` detects the base branch.
- `hooks-create` wires hooks through `$CLAUDE_PROJECT_DIR` and distinguishes guards from conveniences when
  deciding how a hook fails.
- `code-reviewer` is stack-neutral: it reads the project's own standards instead of assuming Python and FastAPI.

## Left out, and why

- `piv-run-full-loop`, `orchestrate-issues` — the chains were broken, and `piv-implement` already runs commit and PR.
- `compose-*` — long builders for CI, headless, SDK and hook automations whose reference scripts lack turn and
  budget caps. Worth reading in the course repo when you build one.
- `prime-backend`, `prime-frontend` — near-copies of `prime-codebase`.
- `system-execution-report`, `system-evolution-review` — `opportunity-scan` covers the same job.
- `agent-browser`, `ast-grep`, `archon-cli` — third-party tools better installed from their own sources.
- `setup-ai-tutor`, the incidents, tracker and planning org plugins — specific to the course's sample project and
  organisation.
- The logging, formatting, stop-gate and baton hooks — project-specific. `hooks-create/examples/` keeps three of
  them as starting points.
