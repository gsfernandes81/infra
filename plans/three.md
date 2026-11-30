# `three`: the off-site backup, live in Singapore — what is left

`three` is the off-site backup in the Argon EON: Leap 16.1 Immutable, its array
LUKS-encrypted and unlocked by hand, pulling Immich from `zero` daily over Tailscale and
running `syncthing-three` for Asia. The end state, the encryption and the backup's
reasoning are in [`docs/decisions.md`](../docs/decisions.md) (§ *`three` is the off-site
backup*, § *The backup's names and layout on `three`*); the backup's open items — the
restore test and PR #22 — are [`three-backup-pull.md`](three-backup-pull.md), tracked as
management-plane phase 11. What the visit did is
[`visit-runbook.md`](visit-runbook.md) § *What the visit did*.

## The second drive → RAID1

`three` still runs one WD Red Plus 4 TB (WD49EFZZ, CMR, 5400 rpm, rated 24/7) as a
single-disk btrfs. The second, bought in Singapore, joins it there and the array is
converted to RAID1 in place, serving throughout:

```sh
btrfs device add /dev/sdX /media/backup
btrfs balance start -dconvert=raid1 -mconvert=raid1 /media/backup
```

Only the two middle bays take 3.5" drives; the two side bays are 2.5" only. The 12 V 5 A
adapter powers the Pi as well, and two 3.5" drives peak at 3.5 A on 12 V at spin-up.

Before trusting a new drive: check its serial with WD, and read `smartctl -d sat -i`,
`-A` (power-on hours near zero) and `-l scterc`.

Until it is in, the data on `three` has one copy — acceptable because `zero` holds the
first — but while checksums still find corruption, only `zero` can repair it. Two drives
from two countries are likely two batches. The side bays stay free: a 2.5" SSD there
could later make a third copy.

## The drives

- **`Load_Cycle_Count`, daily for a drive's first week**: `sudo smartctl -d sat -A
  /dev/<drive> | grep -i load_cycle` (find the drive with `lsblk`). A count climbing
  hundreds a day means the heads park too eagerly, which wore `zero`'s laptop disks —
  lengthen the idle timer while the drives are new.
- Syncthing's full rescan runs daily, not hourly (`rescanIntervalS`).
- The array is scrubbed monthly.
- The drives keep spinning: Syncthing and the backup reach them at random times, and a
  few dozen spin-ups a day wear a disk faster than keeping it spinning, which NAS drives
  are rated for.

## Encryption

Done and unchanged from the plan; the reasoning is decisions.md § *`three` is the
off-site backup* — LUKS with Adiantum, unlocked by hand after each boot, no key file;
Syncthing's identity lives inside the volume, cloudflared's credentials and Tailscale's
node key stay outside. The unlock and unit wiring are
[`hosts/three/leap/README.md`](../hosts/three/leap/README.md) § Unlocking.

## Backups

⚠︎SUPERSEDED by [`three-backup-pull.md`](three-backup-pull.md) — the push became a pull
on 2026-11-19; the reasoning is decisions.md § *`zero`'s backup is pulled by rsync from
snapshots*.

## Syncthing on `three`

Done: `deployments/syncthing-three`, Syncthing 2.0.14 at the digest
`deployments/torrents/compose.yaml` pins, identity inside the encrypted volume. Move it
with `torrents`' once #10913 is fixed.

## Deferred, each until its trigger

- The WD Elements disk and an enclosure for `zero`'s SSD: when the Elements disk shows
  errors or the array passes about 60 %.
- A cache SSD per hard disk: when the data passes about 200 G and the hit ratio falls.
- An SSD in the Argon's side bay: when SSD prices fall.

## Rejected

- **ZFS**, for being out of tree, slow at encryption on a Pi 4, and not what the repo's
  tools read.
- **bcachefs**, which left the mainline kernel in 6.18.
- **btrfs RAID5**, whose write hole is still open in kernel 7.3.
- **Immich on the Argon, or split across boxes.** Immich's server needs more than 1 GB,
  and a split puts the critical service on three boxes with Postgres on the network.
- **Syncthing's encrypted untrusted device as the backup**, for the reasons in
  decisions.md.
- **A key file for `three`'s LUKS**, which protects nothing when the whole box is taken.