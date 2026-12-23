# Working on infra

This repository holds fleet configuration. Keep application source, live data
and secrets out of Git.

## Scope and review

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

## Verifying changes

- Check the working tree first. Preserve unrelated changes. Review the diff
  and scan for secret names and actual secret values before committing.
- Keep tracked system files directly installable with valid `infra-` headers.
  `check-system-drift` only reports; `install-system-file` never restarts services.
- Test checks against known-good state. Report what you verified and what
  still needs confirmation on a host.
- Hosts track `main`. Never rewrite its history, force-push or reset a
  diverged host checkout. Avoid blanket worktree pruning across bind mounts.
