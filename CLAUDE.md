# Taskly

A personal task tracker where a user's tasks can also be operated on by AI agents and other integrations acting as bot users through a REST API. See `CONTEXT.md` for the domain glossary and `docs/features.md` for the numbered requirements.

## Agent skills

### Issue tracker

Issues live as GitHub issues in `semaputnik/taskly`, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical triage roles, each label named after its role (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), plus the factory's execution states `claimed` and `landed`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### Subagent batches

Running several issues through implementer subagents: one shared iteration branch, a checklist before launching, and a fixed brief and report format. See `docs/agents/subagent-brief.md`.

### Development rules

Commands, test safety (never against the development database), migrations and ticket size. See `docs/agents/development.md`.

### Software factory

`/factory run` builds every open, unblocked `ready-for-agent` issue unattended: preflight → build (test-first) → gate (`factory/checks.sh`) → routed reviewers → approver → land on the iteration branch from `factory/config.json`, pushed to `origin`. It never touches `master` (ADR 0016). Plan work with `/to-spec` and `/to-tickets` first; the factory only executes issues.

- State: `factory/jobs/`; job worktrees: `.worktrees/` (both gitignored). `factory/bin/job` is the only writer of job state and of issue labels; `factory/bin/job --help` lists its commands.
- Orchestrator: `.claude/skills/factory/SKILL.md`. Agents: `.claude/agents/factory-*.md`. Gate: `factory/checks.sh`, kept in step with `.github/workflows/`.
- Before a run, the iteration branch must exist on `origin` and `iteration_branch` in `factory/config.json` must name it. Start each new iteration by changing that value.
