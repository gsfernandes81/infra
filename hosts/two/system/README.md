# hosts/two/system

**Raspberry Pi Model B Plus Rev 1.2, `armv6l`, 512 MB** (confirmed Aug 2026) — single-core ARM1176 at 700 MHz, 100 Mbit ethernet sharing a USB 2.0 bus, no crypto acceleration. `MemTotal` is 486 272 kB, so **~475 MB usable**, not the ~490 MB an earlier note here and in `docs/host-setup.md` claimed. Alpine **3.24.1** (not 3.23 — package names moved between the two; see `hosts/two/setup/README.md` step 1).

`two` does **not** join the Leap fleet — its armv6 was the only thing that would have forced the whole fleet onto Debian, and armv6 also rules out the dev tooling, which ships for arm64 and x86-64 only. It is kept, powered on, for a different job.

## No deployment

`two` runs no deployment. Docker and containerd were removed in August 2026, and the `destiny-director` test deployment and its unprivileged deploy account were removed from the repo on 2026-12-23 ([`docs/decisions.md`](../../../docs/decisions.md)). What runs here is `cloudflared`, `crond` and `sshd`. The build is [`../setup/README.md`](../setup/README.md).

## Its job: the lifeboat

Five jobs, all tiny, all suited to hardware that cannot do anything demanding:

1. **Serial console** to `zero` and `one` — a login prompt when a box has dropped to emergency mode with no network.
2. **Power-cycle authority** via a smart plug.
3. **Dead-man's switch** — reports the other hosts' health outward, because a watchdog running on the box being watched is not a watchdog.
4. **Boot-integrity monitoring** — boot time, `/boot` hash, block-device inventory. This is what makes remote unlocking of `zero`'s encrypted volume defensible: it turns "I have no idea whether anyone touched it" into a decision you can actually make.
5. **Independent access path** — Tailscale or WireGuard, separate from cloudflared.

The full case, and the trust logic behind job 4, is in [`docs/roadmap.md`](../../../docs/roadmap.md#5-two--keep-it-as-the-lifeboat).

**Stays on Alpine. It is a `sys` install today, not diskless** — root on `/dev/mmcblk0p2`, 29 G with 27 G free (verified over SSH, Aug 2026). This section previously read as though diskless were already done; it is not. Diskless — running from RAM with the SD card read-only, committed via `lbu commit` — remains the argument for the lifeboat: the box whose purpose is surviving other boxes' failures should be the one least able to die of SD-card corruption. Whichever way that is settled, settle it in [`docs/decisions.md`](../../../docs/decisions.md) rather than by drifting.

**Swap: there is none.** Verified Aug 2026 — no zram, no swap file, no swap partition. `../setup/README.md` step 2 configures zram if wanted; `two` is a `sys` install and persisting boot-path changes is a separate decision for the lifeboat.

Nothing household-critical goes here: no DNS, no backups, no log sink. (The board is a decade old; the card is not — see docs/decisions.md.)

## Tang is not currently possible here

Alpine packages **neither `tang` nor `clevis`** — checked Aug 2026 across `main`, `community` and `edge`, on `armhf`, `armv7` and `aarch64`. Only `jose`, their dependency, is present. So tang cannot be `apk add`-ed on this box, and it would mean either building from source on a 700 MHz CPU or switching to Raspberry Pi OS, which does package both for armhf.

That decision is on hold anyway, and for a better reason: a tang server sitting beside `zero` doesn't protect against theft, it just means the thief takes two boxes instead of one. See the roadmap before doing anything here.

## Tracked `/etc` copies

**Three, since 2026-08-23**, each carrying an `infra-` header naming where it installs:

| file | installs at |
|---|---|
| `cloudflared` | `/etc/init.d/cloudflared` |
| `cloudflared-config.yml` | `/etc/cloudflared/config.yml` |
| `sshd-infra.conf` | sshd's drop-in directory |

`bin/install-system-file` writes them and `bin/check-system-drift` reports on them, on this box as on the others — 2g's cutover runs the former here. This section said "still none" until 2026-08-29, which would tell a reader nothing on `two` is installable from the repo.

What is worth checking by hand on this box now is smaller, and none of it is a hash:

```sh
stat -c '%U:%G %a' ~gavin/infra            # the checkout, wherever it really is
iptables -S OUTPUT | grep -c REJECT        # expect the LAN rules, step 4
cat /etc/local.d/oom.start                 # cloudflared pinned to -1000
```

**Known gap, for when a tracked executable does land here:** `bin/install-system-file`'s `validators_for()` keys on `live.parent == /etc/init.d` and on the filename `fstab`, so an executable installing anywhere else would get **no** post-install check — not even `sh -n`. Widening it is the right fix, but this repo's own rule is to calibrate a new validator against known-good state first, and there is currently no tracked file of that shape to calibrate against. Add the file and the validator together.
