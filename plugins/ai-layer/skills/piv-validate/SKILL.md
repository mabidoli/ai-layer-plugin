---
name: piv-validate
description: Runs this project's full validation suite — tests, type checks, and linting across every part of the stack — then reports overall health. Use before committing, before opening a PR, or after finishing a chunk of work to confirm zero regressions.
---

# Validate

Run every check this project has and report a single PASS/FAIL verdict. This skill ships in a plugin, so it
cannot carry your commands. It finds them in the project, in this order.

## 1. Find the commands

1. **`.claude/references/validation.md`**, if the project has one. It is the source of truth: run exactly the
   commands it lists, from the directories it names, in its order.
2. Otherwise **discover them**, preferring what CI already runs: `.github/workflows/*` (or the CI config the repo
   uses), then `Makefile` / `justfile`, then manifest scripts (`package.json`, `pyproject.toml`, `Cargo.toml`,
   `go.mod`), then the README and the rules file (`CLAUDE.md` / `AGENTS.md`). Cover every surface: a full-stack repo
   has tests, type checks and lint for each side.
3. If discovery finds **no** test, type-check or lint command, stop and report `UNCONFIGURED`, with what you looked
   at. Never report PASS when nothing ran, and never invent a command.

When the commands came from discovery, say so in the report and offer to save them as
`.claude/references/validation.md` so the next run is deterministic. Write that file only when the user says yes.
Its shape is one section per check, each with the working directory and the exact command:

```markdown
# Validation

## Tests
- dir: backend — `uv run pytest -q`
- dir: frontend — `npm test -- --run`

## Type check
- dir: backend — `uv run mypy .`

## Lint
- dir: . — `ruff check .`
```

Two things that make a checker silently lie:

- **Working directory.** Many tools only find their config from the directory they run in. Run each command
  from the directory its config lives in.
- **Exit codes.** A check passes only when its command exits 0. Read the exit code, not the tone of the output.

## 2. Run the checks

Run them in order: tests, type check, lint/format check, then any others the project lists (build, a smoke test).
Keep going after a failure so the report covers everything, and capture the output of every command that fails.
Start a server only when the project's own instructions call for a live smoke test, and stop anything you started.

## 3. Report

- One line per check: ✅ or ❌, the exact command, the directory, and the counts the tool printed.
- **Overall: PASS, FAIL or UNCONFIGURED.** PASS requires that at least one test command ran and every command
  exited 0.
- For every ❌, the failing command and the relevant output.
- Where the commands came from (`validation.md` or discovery).

Do not fix anything here. This skill reports; fixing is a separate step.
