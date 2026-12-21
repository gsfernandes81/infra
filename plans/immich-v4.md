# Immich v4 upgrade

**Proposal, not yet decided or deployed.** `zero` runs Immich v3.3.5 on PostgreSQL
14, from the release file in `deployments/immich/compose.yaml` and our pins and
limits in `compose.override.yaml`. This is the path to v4.0.0, with PostgreSQL 19
as a separate stage in the same sitting because upstream now offers an in-place
upgrade image. Read with `deployments/immich/SOURCE`,
`docs/recovery.md` § *Immich's database* and the upstream
[v4 migration guide](https://immich.app/blog/v4-migration).

## What v4 changes here

- **PostgreSQL 19 is optional now, recommended before v5.** v4 still supports the
  PG14 image `zero` runs; the release's default compose file moves to PG19. The
  `19-vectorchord1.5.0-upgrade` image upgrades PG14–18 in place on first start,
  drops the old vector extensions, copies the cluster, keeps the old one in
  `14.bak`, and leaves the new cluster in `db/19`. Immich rebuilds vector indexes
  on its next start. `db/14.bak` doubles the database on the array until deleted;
  the README says btrfs may make this cheap by cloning, but measure first.
- **The `/cache` directory for the server.** The v4 release compose adds
  `./cache:/cache`. That path is in the repo checkout on `zero`, is untracked
  (would dirty the checkout or need `.gitignore`), and sits on the SD card, not
  the SSD (`/var/lib/docker` is on `sda2`). **Use a named volume instead:**
  `server-cache:/cache` in the override replaces upstream's `./cache:/cache`
  because Compose merges volumes by target path. Tested with Compose 5.6.1:
  the override yields the same three mounts, with Docker's own labeled volume on
  `sda2`. It also avoids adding an SELinux-labelled bind under `/home`.
- **Machine learning v2 is now the default.** We already set
  `MACHINE_LEARNING_MODEL_REVISION: v2` in the override, and the volume carries
  those models; keep the line explicit until v4 is confirmed running. No model
  download or job rerun is expected.
- **System config layering, Helmet, API and mobile.** We use no
  `IMMICH_CONFIG_FILE` or `IMMICH_CONFIG_*` variables, so the layered-config
  change has nothing to activate. Helmet headers are now on by default; check
  the web UI and mobile apps after deploy (no custom map style is configured
  here). No in-repo caller uses the changed endpoints or form bodies. Mobile
  apps on v2 stop working against v4, so bring clients to v3/v4 first.
- **v4.0.0 includes the v3.4.3 exiftool fix.** The v4.0.0 changelog compares
  from v3.4.3; reading the 3.3.6–4.0.0 notes found no other compose or variable
  change besides the ones below.

## Image pins and an upstream discrepancy

The v4.0.0 **release asset** `docker-compose.yml` (the URL `SOURCE` names) has
**no digest on the PostgreSQL image**, unlike v3.3.5's file. The file at the
v4.0.0 **git tag** pins `19-vectorchord1.5.0@sha256:863f1c…`, but that manifest
was built 2026-12-14, before base-images commit `977791e` (2026-12-18), which
drops **both** `vchord` and `pgvecto.rs` from the old cluster and falls back to
`--copy` when `copy_file_range` fails. Our old image is
`14-vectorchord0.4.3-pgvectors0.2.0`, so the older image is the wrong one to use.

The registry's current manifests, both from `977791e`, are the ones to pin:

- `immich-server:v4.0.0@sha256:88829492f94adbfd74200408039fb0be870ebeff1c374976a55a8bfdc7f90ed0`
- `immich-machine-learning:v4.0.0@sha256:bf48002b2d1a0e0a63fd4c9d9f43e554fc92c3f488bcf11952f3efe33fb5ca87`
- `postgres:19-vectorchord1.5.0@sha256:a1c18549fff597b92a7b7dbe25aac3f0a284195b2ca49d89a5fb15a1a226e0c3`
- `postgres:19-vectorchord1.5.0-upgrade@sha256:2f889bba4bae8f4dea738d6211339cd062a9ff59793d8eeafc820e2874c4d5ed`

Take the v4.0.0 release asset into `compose.yaml` unmodified (its valkey digest
changes to `3add1a…` and it adds `./cache`), and keep the database pin in
`compose.override.yaml`. Add `ghcr.io/immich-app/postgres` to an `enabled: false`
package rule in `renovate.json`, or Renovate would start proposing majors once
it appears in the override. Update the override header, `SOURCE`'s description
of what the override holds, and `.env.example`'s `IMMICH_VERSION` to `v4`. The
live `.env` on `zero` can move to `v4` too, though the override pins the images
and `IMMICH_VERSION` no longer selects them.

## Recommended: two stages in one sitting

Do not combine the app's schema migration and the PostgreSQL major upgrade in
one confirmed deploy. Each stage has its own deploy-play dump, its own
verification, and one cause if something fails. Do both away from the top of
the hour and `three`'s 01:00 UTC pull: an hourly snapshot taken mid-upgrade is
not a database restore point.

### Before either stage, on `zero`

- `sudo bin/check-mount-guards`; confirm `/media/immich` is mounted.
- `df -h /media/immich /var/backups/immich /var/lib/docker`; `sudo du -sh
  /media/immich/db`; `sudo docker system df`. The dump hook wants 2 GiB or twice
  the largest dump free in `/var/backups/immich`; the PG19 upgrade wants room
  for a second copy of the database on the array, and the new `-upgrade` image
  is large on the 64 GiB Docker partition. Run `server-prune-images.yml --check`
  first if space is tight.
- Confirm no config file or config env is in use:
  `grep -E '^[[:space:]]*IMMICH_(CONFIG|HELMET)' ~/infra/deployments/immich/.env`
  should print nothing.
- Bring phone/tablet Immich apps to v3/v4.
- Check the latest hourly snapshot of `immich` exists; note the newest dump in
  `/var/backups/immich`. Keep the pre-v4 dump from Stage 1's hook: three
  confirmed deploys rotate the newest-three set. Either copy it off `zero`
  after it is printed (root-only, it holds credentials) or pass
  `-e immich_dump_keep=6` to the upgrade plays.
- Known risk, not new to this change: restoring a dump has never been rehearsed
  on this fleet (`docs/recovery.md`). If there is time, prove a restore of the
  existing v3.3.5 dump into a throwaway Postgres container before starting.

### Stage 1: v4.0.0 on PostgreSQL 14

Files in one commit:

- `compose.yaml`: the v4.0.0 release asset, unmodified.
- `compose.override.yaml`: v4.0.0 image pins; `server-cache:/cache` plus top-level
  `server-cache:`; database image temporarily pinned back to the current PG14
  line `ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0@sha256:bcf633…`;
  resource limits and `MACHINE_LEARNING_MODEL_REVISION: v2` unchanged. Mark the
  database pin as temporary for Stage 2.
- `renovate.json` as above; `.env.example` and the comments in `SOURCE` and the
  override.
- Update the docs this affects (at least the override/SOURCE headers; note the
  v4 decision in `docs/decisions.md` when taken). `docs/fleet-inventory.md` is
  regenerated after deployment, not hand-edited.

Check the rendered Compose diff locally (the deployment play compares container
IDs, not files): against the v3.3.5 render, expect only the server/ML images,
the database image being equal to today's, the valkey digest, and the `/cache`
named volume. Then from the control node:

1. `ansible-playbook playbooks/server-deploy-compose.yml -e deployment=immich --check -K`
   — expect the plan to recreate `immich_server`,
   `immich_machine_learning` and `immich_redis`, and leave
   `immich_postgres` alone.
2. Run the same without `--check`; answer `y`. The prepare hook dumps the PG14
   database to `/var/backups/immich/immich-<stamp>-v3.3.5.sql.gz`; record the
   printed path and preserve it as above.
3. Wait for the v4 server migration; verify the printed recreated IDs, all four
   containers up/healthy, and `docker inspect immich_server` shows the named
   volume at `/cache`. Confirm the image labels/digests on `zero` are v4.0.0.
4. Smoke-test: version endpoint, web login, timeline/thumbnails, search and
   faces (ML and vector extensions), a mobile app upload; read the server and
   PostgreSQL logs for migration errors. `immich-server` logs should name v4.

**Rollback of Stage 1 is a restore, not an image revert.** Reverting the image to
v3.3.5 against a v4-migrated database is not supported; restore the pre-v4 dump
into an empty database per `docs/recovery.md` / Immich's restore procedure.

### Stage 2: PostgreSQL 19, then its regular image

Keep Stage 1 running and verified first.

**2a — upgrade start.** Commit the override's database image as
`ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade@sha256:2f889b…`, leaving
everything else alone. Run the deploy play `--check`, then for real. Expect only
`immich_postgres` to be recreated. The prepare hook dumps the current database
again (`v4.0.0` label). On start the upgrade image:

- stops the old cluster, starts its bundled PG14 server, drops `vchord` and
  `vectors` from every database, stops it;
- runs `pg_upgrade` into `db/19.tmp`, then commits to `db/19` and moves the old
  cluster to `db/14.bak`;
- starts PG19. `immich_server` may show connection errors while this runs and
  should recover.

Watch `docker compose logs -f database` for
`Major upgrade 14 -> 19 complete`; the play's settle wait is about five
minutes, so if the upgrade takes longer read the logs rather than killing the
container. After it is healthy:

1. Confirm with `psql` (`SELECT version();`,
   `SELECT extname, extversion FROM pg_extension;`) that it is 19, `vchord`
   1.5.0 is the vector extension, and no `vectors` extension remains; confirm
   `/media/immich/db/19` and `/media/immich/db/14.bak`.
2. **Restart `immich_server` once** (`sudo docker compose restart immich-server`
   in `~/infra/deployments/immich`) so v4 creates the extension and rebuilds
   vector indexes; the deploy only recreated the database container. Verify
   search/faces and that any re-index jobs finish without errors.
3. Keep `db/14.bak` until the switch to the regular image is proven.

**2b — regular image.** Change the override's database image to
`ghcr.io/immich-app/postgres:19-vectorchord1.5.0@sha256:a1c185…`, run the deploy
play `--check` and then real. Only `immich_postgres` is recreated; the prepare
hook takes one more dump. Verify all four containers and `SELECT version()`.

Then, once satisfied:

- Measure `du -sh /media/immich/db/14.bak`, then remove only that path. It stays
  in hourly snapshots until snapper's rotation, and `three` may pull it in a
  snapshot taken before deletion; that is harmless but worth knowing before
  deleting. Never remove `db/19`.
- Update `docs/recovery.md` (PG19 cluster is in `db/19`, `14.bak` is the old
  cluster, restore starts from an empty database) and `plans/visit-runbook.md`
  § Slice 4 (a pre-upgrade PG14 snapshot needs the old PG14 image, not the one
  now in `compose.yaml`).
- Run `server-prune-images.yml -e target=zero --check -K` and then for real to
  drop unused v3.3.5/PG14 images once rollback is no longer needed;
  `server-generate-fleet-inventory.yml` refreshes the committed inventory.
- Record the decisions (v4.0.0 pins, named cache volume, PG19 upgrade and the
  old-cluster deletion) in `docs/decisions.md`, and delete this plan when both
  stages are done and their docs are updated.

## Open choices for the owner

- **Staged (recommended) or one-go:** Stage 1 on PG14 then Stage 2 in the same
  sitting gives two smaller fault domains and three redeploy runs; combining
  v4 with 2a saves one dump/restart but puts two irreversible migrations behind
  one confirmation. Either way 2b still follows.
- **Cache volume:** the named volume on `sda2` is proposed; the alternative is
  upstream's `./cache` bind with a `.gitignore` entry and an SELinux label,
  accepting SD-card cache storage inside the checkout.
- **`-upgrade` image:** switch promptly to the regular image (recommended, and
  what Stage 2b does), or stay on `-upgrade` and skip 2b for now.
- **Pre-v4 dump:** preserve it by copying it off `zero` (root-only; it holds
  credentials) or by raising the hook's retention for these runs.
