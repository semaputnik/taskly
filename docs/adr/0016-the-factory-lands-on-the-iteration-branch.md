# 0016. The factory lands on the iteration branch, and only a human merges into master

- Status: accepted
- Date: 2026-12-15

## Context

Work in this repository is done partly by coding agents. Until now an agent built one issue, opened a pull request against the iteration branch and merged it once CI was green (`docs/agents/subagent-brief.md`); the owner reviewed the iteration branch as a whole before it reached `master`, whose ruleset requires an approval from someone other than the last pusher.

The software factory (`/factory run`, `.claude/skills/factory/SKILL.md`) runs `ready-for-agent` issues unattended through a fixed pipeline: a preflight, a test-first build, a local gate (`factory/checks.sh`) that runs what CI runs, reviewers routed by risk and surface, and an approver. A pull request per issue would add a CI run the gate already did, and an agent merging its own pull request is no review at all.

## Decision

- Work is grouped into **iteration branches** cut from `master` (`iteration-YYYY-MM-DD`), named in `factory/config.json`.
- Each factory job builds on its own branch (`factory/<issue>-<slug>`) in a worktree under `.worktrees/`.
- **The factory may push a job's commits straight to the iteration branch**, without a pull request, once the gate passed on the commit that lands, every routed reviewer passed it and the approver decided MERGE. Only `factory/bin/job land` pushes, and only to the iteration branch.
- **Only a human merges an iteration branch into `master`**, through a GitHub pull request that closes the iteration's landed issues. The factory never pushes to `master`, never opens or merges a pull request and never deploys.
- Commits carry the operator's git identity, with a `Co-Authored-By` trailer for the agent.

## Consequences

- CI does not see a factory job until the iteration's pull request is open; the gate is what stands in for it, so it must keep mirroring the CI workflows (Playwright included) and stays a protected path that a job may not change.
- An issue the factory finished is labelled `landed` and stays open until the iteration reaches `master`; blockers count as resolved once they have landed.
- The human review happens once per iteration, on the iteration → `master` pull request, instead of once per issue. Anything the approver is unsure of escalates to the owner (`ready-for-human`) instead of landing.
- Subagent batches that open a pull request per issue (`docs/agents/subagent-brief.md`) remain possible for work outside the factory, into the same kind of iteration branch.
