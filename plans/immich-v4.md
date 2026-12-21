# Immich v4 upgrade

**Owner-chosen direction, 2026-12-21; the combined upgrade ran and the regular image switch is committed, to deploy.** `zero` moved from Immich v3.3.5 on PostgreSQL 14 to v4.0.0 and PostgreSQL 19 from the release file in `deployments/immich/compose.yaml` and our pins and limits in `compose.override.yaml`. The path was **one combined v4.0.0 + PostgreSQL 19 upgrade** through the `-upgrade` image, then switching to the regular PG19 image as soon as v4 was seen working. The server cache is a named volume on the SSD; the local dump copy was skipped because `three` held a recent pull, with the deploy hook's own off-array dump left on `zero`. Read with `deployments/immich/SOURCE`, `docs/recovery.md` § *Immich's database* and the upstream [v4 migration guide](https://immich.app/blog/v4-migration).

## What v4 changes here

- **PostgreSQL 19 by the `-upgrade` image, once.** Upstream makes PG19 optional
  in v4 and deprecates PG<18 in v5. The regular PG19 image refuses a PG14
  cluster, so the combined upgrade must start with
  `ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade` and only then move to
  the regular `19-vectorchord1.5.0`. The upgrade image starts the bundled PG14
  briefly to drop `vchord` and `pgvecto.rs` (`vectors`) from every database,
  runs `pg_upgrade` into `db/19.tmp`, commits `db/19`, moves the old cluster to
  `db/14.bak`, and starts PG19. Immich rebuilds vector indexes on its next start.
- **The `/cache` directory for the server.** The v4 release compose adds
  `./cache:/cache`, which would be inside the repo checkout on the SD card and
  need `.gitignore`/SELinux handling. The owner chose a **named Docker volume**
  instead: `server-cache:/cache` in the override, replacing upstream's
  `./cache:/cache` because Compose merges volumes by target path. Tested with
  Compose 5.6.1: the rendered mounts are `/data`, the named `/cache` volume and
  `/etc/localtime:ro`; the volume lives on `/var/lib/docker` on `sda2`, is
  labeled by Docker, and is not in snapper snapshots.
- **Machine learning v2 is now the default.** We already set
  `MACHINE_LEARNING_MODEL_REVISION: v2` in the override, and the model volume
  carries those models; keep the line explicit until v4 is confirmed running. No
  model download or job rerun is expected.
- **System config layering, Helmet, API and mobile.** We use no
  `IMMICH_CONFIG_FILE` or `IMMICH_CONFIG_*` variables, so layered config has
  nothing to activate. Helmet headers are now on by default; check the web UI
  and mobile apps after deploy (no custom map style is configured here). No
  in-repo caller uses the changed endpoints or form bodies. Mobile apps on v2
  stop working against v4, so bring clients to v3/v4 first.
- **v4.0.0 includes the v3.4.3 exiftool fix.** The v4.0.0 changelog compares
  from v3.4.3; reading the 3.3.6–4.0.0 notes found no other compose or variable
  change besides the ones above.

## Image pins and the upstream PostgreSQL image issue

The v4.0.0 **release asset** `docker-compose.yml` (the URL `SOURCE` names) has
**no digest on the PostgreSQL image**, unlike v3.3.5's file. The file at the
v4.0.0 **git tag** pins `19-vectorchord1.5.0@sha256:863f1c…`, but that manifest
was built 2026-12-14 from commit `9a73a2b`, before base-images commits
`5752fea` (fall back to `--copy` when `copy_file_range` fails) and `977791e`
(drop `pgvecto.rs` as well as `vchord` from the old cluster). Our old image is
`14-vectorchord0.4.3-pgvectors0.2.0`, so the fixes matter. **The issue is not
fixed in the digest the v4.0.0 tag pins; it is fixed in the current registry
manifests, built 2026-12-18 from `977791e`, which we pin ourselves:**

- `immich-server:v4.0.0@sha256:88829492f94adbfd74200408039fb0be870ebeff1c374976a55a8bfdc7f90ed0`
- `immich-machine-learning:v4.0.0@sha256:bf48002b2d1a0e0a63fd4c9d9f43e554fc92c3f488bcf11952f3efe33fb5ca87`
- `postgres:19-vectorchord1.5.0-upgrade@sha256:2f889bba4bae8f4dea738d6211339cd062a9ff59793d8eeafc820e2874c4d5ed`
- `postgres:19-vectorchord1.5.0@sha256:a1c18549fff597b92a7b7dbe25aac3f0a284195b2ca49d89a5fb15a1a226e0c3`

Take the v4.0.0 release asset into `compose.yaml` unmodified (its valkey digest
changes to `3add1a…` and it adds `./cache`), and keep both PostgreSQL pins in
`compose.override.yaml`. Update the override header, `SOURCE`'s description of
what the override holds, and `.env.example`'s `IMMICH_VERSION` to `v4`. The
live `.env` on `zero` can move to `v4` too, though the override pins the images
and `IMMICH_VERSION` no longer selects them.

## Before the combined deploy, on `zero`

- `findmnt /media/immich`; confirm `/media/immich` is mounted.
- `df -h /media/immich /var/backups/immich /var/lib/docker`; `sudo du -sh
  /media/immich/db`; `sudo docker system df`. The dump hook wants 2 GiB or twice
  the largest dump free in `/var/backups/immich`; the PG19 upgrade wants room
  for a second copy of the database on the array (btrfs may share blocks, but
  measure), and the `-upgrade` image is large on the 64 GiB Docker partition.
  Check `server-prune-images.yml -e target=zero --check -K` if space is tight.
- **No backup pull is running**, and the next is far enough away: the pull runs
  from `three` at 01:00 UTC ± up to 10 minutes and can take hours (93–97 GB at
  32 Mbit/s). Check both sides, since either is enough to answer:

  ```fish
  # from a control node with a tailnet route to three: active/activating means pull or snapshot in progress
  ssh three 'systemctl is-active backup-pull.service backup-snapshot.service; systemctl list-timers --all backup-pull.timer'

  # on zero, works on the LAN even if three is unreachable: a process owned by backup means a pull is connected
  ssh zero-local 'ps -u backup -o pid,etime,args'
  ```

  On `zero` the active pull shows as `rsync --server --daemon
  --config=/etc/rsyncd-backup.conf` owned by `backup`; an empty list means no
  pull is connected. If one is in progress, wait for it to finish; do not kill
  it. Schedule the upgrade to finish before the next `backup-pull.timer` run,
  not spanning 01:00 UTC. The hourly snapshot at the top of the hour is quick
  and harmless to the live data, but avoid starting right before one.

- Confirm no config file or config env is in use:
  `grep -E '^[[:space:]]*IMMICH_(CONFIG|HELMET)' ~/infra/deployments/immich/.env`
  should print nothing.
- Bring phone/tablet Immich apps to v3/v4.

### The pre-upgrade dump

The deploy hook dumps after you answer `y` and does not pause before `up`, so a
local copy needs its own dump before the play. **On 2026-12-21 the owner skipped
the local copy**, because `three` already held a recent pull; the hook still
took its own off-array dump to `/var/backups/immich/` before `up`, named for
`v3.3.5`. For a later run that wants a local copy, take one by hand on `zero`
(in fish, as in `docs/recovery.md`):

```fish
sudo -v
sudo mkdir -p -m 700 /var/backups/immich
set f /var/backups/immich/immich-(date -u +%Y%m%dT%H%M%SZ)-manual.sql.gz
sudo docker exec immich_postgres sh -c 'pg_dumpall --clean --if-exists -U "$POSTGRES_USER"' | gzip | sudo sh -c "umask 077; cat > $f.partial"
sudo sh -c "gzip -cd $f.partial | tail -n 3"   # must say: PostgreSQL database cluster dump complete
sudo mv $f.partial $f
echo $f
```

Then from the owner's machine on the LAN, using `ssh zero-local` (replace
`<dump>` with the printed path). The `/home/gavin` copy is only a 0600 staging
point, because `/var/backups/immich` is root-only:

```fish
ssh -t zero-local 'sudo install -o gavin -g gavin -m 600 <dump> /home/gavin/immich-pre-v4.sql.gz'
mkdir -p -m 700 ~/immich-backups
scp zero-local:/home/gavin/immich-pre-v4.sql.gz ~/immich-backups/
chmod 600 ~/immich-backups/immich-pre-v4.sql.gz
ssh zero-local sha256sum /home/gavin/immich-pre-v4.sql.gz
sha256sum ~/immich-backups/immich-pre-v4.sql.gz
gzip -t ~/immich-backups/immich-pre-v4.sql.gz
ssh zero-local rm -f /home/gavin/immich-pre-v4.sql.gz
```

The two hashes must match and `gzip -t` must print nothing. The manual dump
counts toward the hook's newest-three rotation, which is why it is copied now.
The deploy hook still takes its own off-array dump before `up`, named for
`v3.3.5`; note that path as well. Keep the local copy root/mode 600 and out of
the repo; it holds every user password hash and API key.

## Combined upgrade: v4.0.0 + PG19 via `-upgrade`

Committed 2026-12-21; the owner deploys it from the control node. Files in the commit:

- `compose.yaml`: the v4.0.0 release asset, unmodified.
- `compose.override.yaml`: v4.0.0 server/ML pins; `server-cache:/cache` plus
  top-level `server-cache:`; database image
  `ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade@sha256:2f889b…`;
  resource limits and `MACHINE_LEARNING_MODEL_REVISION: v2` unchanged. Mark the
  database pin as the upgrade image, not the final one.
- `.env.example` `IMMICH_VERSION=v4`, and comments in `SOURCE` and the override.
  Update the docs this affects; record the v4/PG19/cache decisions in
  `docs/decisions.md` when taken. `docs/fleet-inventory.md` is regenerated
  after deployment, not hand-edited.

Rendered Compose diff locally with Compose 5.6.1: expect the server and ML
images, the valkey digest, the `/cache` named volume, and the database image
changing to the upgrade image; resource limits and the `/data` and
`/etc/localtime:ro` mounts unchanged. Then from the control node:

1. `ansible-playbook playbooks/server-deploy-compose.yml -e deployment=immich --check -K`
   — expect **all four** containers planned for recreate (server, ML, redis,
   postgres). Check the printed plan before answering.
2. Run the same without `--check`; answer `y`. The prepare hook dumps PG14 to
   `/var/backups/immich/immich-<stamp>-v3.3.5.sql.gz` and verifies its trailer;
   record the path. Then `up` recreates all four. The database container runs
   the upgrade while the server starts against it; the server may log
   connection errors or restart during the upgrade and should come up healthy.
   Watch `docker compose logs -f database` for
   `Major upgrade 14 -> 19 complete`, and server logs for the v4 migration and
   vector-index rebuild. The play's settle wait is about five minutes; if the
   upgrade runs longer, read the logs rather than killing the database
   container.
3. When the play reports all containers up, verify:
   - all four healthy, `immich_server` and `immich_machine_learning` labels and
     digests are v4.0.0, `immich_postgres` runs the `-upgrade` image, and
     `docker inspect immich_server` shows the named volume at `/cache`;
   - in `immich_postgres`: `SELECT version();` is PostgreSQL 19,
     `SELECT extname, extversion FROM pg_extension;` shows `vchord` 1.5.0, the
     depended-on pgvector `vector` (0.8.1 from the old cluster, within v4's
     `>=0.7 <2` range), and no `vectors` (pgvecto.rs), an asset count matches,
     and `/media/immich/db/19` and `/media/immich/db/14.bak` exist;
   - web login, timeline, thumbnails, search and faces (ML and vector indexes),
     a mobile upload, and server/PostgreSQL logs for migration errors.
   - If search or faces show indexing work, let the jobs finish; Immich
     rebuilds vector indexes on the first v4 start after the extension drop.

## Switch to the regular PG19 image

Committed 2026-12-21 after the combined upgrade was verified on `zero`; the owner deploys it from the control node.

1. Run the deploy play `--check` then for real. Expect **only** `immich_postgres` recreated; the hook takes one more dump (`v4.0.0`), and the server keeps running and reconnects. Verify all four containers and `SELECT version();` again.
2. Measure `sudo du -sh /media/immich/db/14.bak`, then remove only that path.
   Do it before the next top-of-hour snapshot if possible, so `three`'s next
   pull does not copy the old cluster; any hourly snapshot that already holds
   it stays on `zero` until snapper's rotation. Never remove `db/19`.
3. Update `docs/recovery.md` (PG19 cluster is in `db/19`, `14.bak` is the old
   cluster, restore starts from an empty database) and `plans/visit-runbook.md`
   § Slice 4 (a pre-upgrade PG14 snapshot needs the old PG14 image, not the one
   now in `compose.yaml`).
4. Once rollback is no longer needed, run
   `server-prune-images.yml -e target=zero --check -K` and then for real to drop
   unused v3.3.5/PG14 images; `server-generate-fleet-inventory.yml` refreshes
   the committed inventory.
5. Record the decisions in `docs/decisions.md`, and delete this plan when the
   switching and docs are done.

## Way back

**Rolling back from v4 is a restore, not an image revert.** The v4 server
migrates the database on first start; reverting the images against a migrated
database is not supported. The old cluster at `db/14.bak` has had its vector
extensions dropped by the `-upgrade` script, so it is not a clean fallback
either. To go back, restore `immich-pre-v4.sql.gz` (or the hook's pre-v4 dump)
into an empty database per `docs/recovery.md` / Immich's restore procedure,
with the v3.3.5 compose files and PG14 image, moving the current
`/media/immich/db` aside on the same array first and keeping it until the
restore is proved. The restore has not been rehearsed on this fleet; the
pre-upgrade dump on `zero` (and the recent pull on `three`) is the way back, and
`three`'s copy is the one that survives losing `zero`.
