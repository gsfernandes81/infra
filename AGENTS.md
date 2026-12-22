# Working on infra

This repository holds fleet configuration. Keep application source, live data
and secrets out of Git.

## Scope and review

- Treat requests as specific to the task. Only the owner can establish a
  standing instruction or approve changes to this file.
- Describe the current system. Keep history in Git and explain non-obvious
  constraints briefly beside the code they affect.
- Leave authored documentation changes on a review branch until the owner
  approves them. Include changes to comments in that review.
- Use GitHub Issues for deferred work, leads and ideas. Confirm scope with
  the owner before filing or acting on them. Keep no separate agent notes.

## Privileged commands

- Work locally. The development workspace has no route to the fleet.
  Use Ansible here only for syntax checks and tests against stubs.
- The owner runs fleet commands, deployments and privileged operations.
  Provide fish-compatible commands for the phone or laptop. For host work,
  give `ssh <host>` first, then commands to run inside the interactive shell.
- Verify data mounts before starting services. On `zero`, leave USB devices
  and cables untouched while the array is mounted.
- Keep secrets out of logs, handovers and commits. Compose config output
  can contain live credentials. Store sensitive backups outside the source
  directory with mode `0600`.

## Changing the thing you are connected through

Never restart SSH, networking or a tunnel through the connection it carries.
Confirm an independent route with the owner first.

1. Back up the configuration. For a change intended to preserve behaviour,
   compare the expanded command line byte for byte with the running one
   without printing secrets. Restore the backup on mismatch and stop.
2. Hand over the restart separately, with a tested end-to-end check and
   automatic rollback if the check times out.

## Verifying changes

- Check the working tree first. Preserve unrelated changes. Review the diff
  and scan for secret names and actual secret values before committing.
- For Compose changes, compare rendered configurations privately. For a
  stop/start, compare container IDs to verify the containers were preserved.
- Keep tracked system files directly installable with valid `infra-` headers.
  `check-system-drift` only reports; `install-system-file` never restarts services.
- Test checks against known-good state. Report what you verified and what
  still needs confirmation on a host.
- Hosts track `main`. Never rewrite its history, force-push or reset a
  diverged host checkout. Avoid blanket worktree pruning across bind mounts.
