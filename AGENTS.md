# Working on infra

This repository holds fleet configuration. Keep application source, live data
and secrets out of Git.

## Scope and review

- Keep the shared checkout on `main`. Use it only for inspection and for
  syncing with `origin/main` when asked. Never switch its branch. If it is on
  another branch, detached or has uncommitted changes, report that and stop.
  After fetching `origin`, report any local commits outside `origin/main`
  and stop. Otherwise, run `git merge --ff-only --no-overwrite-ignore origin/main`.
- Before any other local writes, create or resume a dedicated Git worktree for
  your task. Each agent that writes needs its own worktree and branch.
- After confirming your work merged into `main`, remove your worktree and
  local branch. Check for uncommitted files (including ignored files) and
  commits outside the merge. If unsure, keep both and report why. Never
  force cleanup or prune other sessions' worktrees.
- Treat requests as specific to the task. Only the owner can establish a
  standing instruction or approve changes to this file, but you may suggest
  them.
- Describe the current system. Keep history in Git and explain non-obvious
  constraints briefly beside the code they affect.
- Leave authored documentation changes on a review branch until the owner
  approves them. Include changes to comments in that review.
- Use GitHub Issues for deferred work, leads and ideas. Confirm scope with
  the owner before filing or acting on them. Keep no separate agent notes.

## Fleet state

- Issues and branches describe proposals. Configuration on `main` describes
  the desired state. A commit alone does not prove deployment.
- Generated reports show what was observed when collected. Ask the owner
  for a fresh check only when the answer could change how you proceed.
- Flag unexpected differences and suggest options. The owner decides how
  to resolve them.

## Privileged commands

- Work locally. The development container has no route to the fleet.
  Use Ansible here only for syntax checks and tests against stubs.
- The owner runs fleet commands, deployments and privileged operations.
  Provide fish-compatible commands. Immediately before each command block,
  say which machine and directory to run it in.
- Before proposing changes that could interrupt remote access, confirm an
  independent route to the host and agree on a recovery procedure with the owner.
- Keep secrets out of logs, handovers and commits. Compose config output
  can contain live credentials. Store sensitive backups outside the source
  directory with mode `0600`.

## Making and verifying changes

- Check the working tree first. Preserve unrelated changes.
- Consider how existing installations reach the proposed configuration.
  Identify migration, downtime, data loss and recovery implications.
- Verify that checks distinguish success from failure. Where practical,
  demonstrate both outcomes and confirm failures occur for the expected reason.
- Review the diff and run relevant automated checks before committing.
- Hosts track `main`. Never rewrite its history, force-push or reset a
  diverged host checkout.
