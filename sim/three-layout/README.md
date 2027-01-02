# Three: split-mount rehearsal

These fixtures are for [#30](https://github.com/gsfernandes81/infra/issues/30)
and [#113](https://github.com/gsfernandes81/infra/issues/113). Nothing installs
them. The receiver still uses `/media/backup` on the running configuration.

On the unprivileged Linux development controller, from the task worktree root:

```fish
python3 -B sim/test-three-layout.py -v
python3 -B sim/test-restore-metadata.py -v
```

The tests need libselinux, systemd tools, a C compiler, dynamically linked
rsync and a temporary filesystem supporting user xattrs. They exercise the
repository's storage planner, modelled mount units, private file-context
lookups and both rsync modules over a local shell. No block devices, SSH
connections, system policy edits or running services are needed.

## KVM rehearsal

The draft PR workflow uses `run-leap.sh` on an isolated Ubuntu runner with
KVM, QEMU, e2fsprogs, curl and OpenSSH. It boots the checksum-verified Leap
image on a disposable overlay. Combustion installs packages through QEMU
user networking. SSH uses a pinned throwaway host key on loopback. All guest
scripts are for this VM only. They format two empty synthetic virtio disks.

The guest checks an expected exit 23 from removing `security.selinux` when
the source has only a mount label. For the known uniform fixture it instead
tests an explicit destination policy after transfer. For stored source labels
it tests the daemon filter alone. The repeat-pull control expects Leap rsync
3.4.1 to lose a saved named ACL with `--inplace`. The runner verifies the
upstream 3.5.3 source digest and builds a separate binary in the guest.
Only the pull client changes after the first snapshot. It must retain the
ACL with `--inplace` against the packaged sender. Both restore endpoints
still use the packaged version. Revisit the negative controls if package
behaviour changes.
The rehearsal does not measure that cost or exercise a real application,
encrypted boot, physical hardware or the production SSH route.

## Proposed paths on the same encrypted filesystem

| Top-level path | Mount | Consumer |
|---|---|---|
| `immich-backup` (new, root-owned) | `/media/immich-backup` | Pull, Snapper, scrub and read-only restore |
| `syncthing` (existing) | `/media/syncthing` | Syncthing |
| `samba` (existing) | `/media/samba` | Samba |

Use the backup mount as the single unlock target. Its unit is
`media-immich\x2dbackup.mount`. `primary.conf` requests the siblings, Docker
and the two timers. `follow-backup.conf` orders both sibling mounts and both
timers after the primary and stops them with it. `docker.conf` checks both
container mounts without pulling either in at boot. A wanted unit can fail
independently: successful unlock alone does not prove all three mounts worked.
Verify the filesystem UUID and **each subvolume ID**, including the nested
`current`, before releasing consumers. A mountpoint check alone can accept
the wrong subvolume on this shared filesystem.

## Checks before changing desired state

1. Rehearse on disposable enforcing Leap with the installed rsync, Btrfs and
   Snapper versions. Record subvolume IDs, read-only flags, completion markers,
   paths and metadata. Identify an existing receiver snapshot with a matching
   sender snapshot; retention may have removed earlier pairs. A parent
   snapshot does not capture nested subvolumes.
2. Pause timers and fence automatic activation, including Docker's socket and
   restart policies. Wait for active jobs, stop the two workloads and Docker,
   and exclude concurrent restores. Budget downtime for both shares and backup.
   Remove all mounts of this filesystem before testing without `context=`.
   Inspect actual labels before any relabelling.
3. From **one** top-level mount, create the new parent. Rehearse a rename-only
   move of the `immich/current` subvolume into it. Stop on failure, with no
   recursive copy fallback. [Linux 6.12 `btrfs_rename`](https://github.com/torvalds/linux/blob/v6.12/fs/btrfs/inode.c)
   allows subvolume links to cross parent roots; ordinary files cannot do this.
   Copy and verify `state/` and root-owned `last-pulled` separately with their
   original permissions and ownership. Reject partial markers, unknown files
   or changed IDs. Keep the old control files and independent recovery trees.
4. Update the primary in host vars, managed tables, mount drop-ins, Docker
   conditions, both Compose binds and required mounts, Samba preflight, pull
   script and sandbox, snapshot and scrub units, timers, Snapper config and
   restore module as one coordinated cutover. Retire stale drop-ins. Keep the
   `[immich]` module rooted at `/media/immich-backup` only. Recreate containers
   with verified new binds before allowing automatic restarts. Confirm a locked
   boot stays locked, a missing sibling prevents Docker startup, and no backup
   job can write to an unmounted directory.
5. Check effective contexts against the installed policy, including existing
   local rules. The fixture leaves snapshot payloads unmatched; another rule
   could still match them. Exclude snapshot trees explicitly during relabelling.
   Keep read-only history intact. Test both containers, the first and repeat
   pulls, Snapper creation and enumeration, and check for AVCs and errno 95.
6. Compare old and new samples. Verify the source's actual `security.selinux`,
   three's saved `user.rsync.security.selinux`, three's native label and the
   restored label separately. Zero also has `context=`; a displayed label alone
   does not establish that rsync received a source xattr. The candidate **daemon**
   filter excludes the native attribute before fake-super decoding in the local
   fixture. A client exclusion can discard the recovered label. Require exit
   zero, matching data, numeric metadata, ACLs, other xattrs, correct destination
   labels and application access. Reject missing source metadata even on exit
   zero. Verify denial of a required label write still fails.

Before releasing any writer, rehearse reversing the rename, restoring original
mounts, metadata, service files and binds, and checking the old IDs and markers.
The storage transaction covers only the tables. After new writes or snapshots,
freeze writers again and reconcile current data and markers before rollback;
the old control files may now be stale. Keep timers fenced until both endpoints
are verified, then resume only previously active jobs and check a scheduled cycle.
