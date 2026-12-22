# What's left

All four hosts are in this repo now: `hosts/<host>/` carries each one's deployments as symlinks into `deployments/`, plus its tracked `/etc` copies. None of what follows is urgent, and none of it should be started remotely. The order of what is next is [`management-plane.md`](management-plane.md) § *Phases*; this file holds the longer reasoning behind some of those phases.

## 1. Onboard `zero` into this repo — done

`hosts/zero/` carries `immich` and `syncthing` and its tracked `/etc` copies; `two` followed, with `destiny-director` and [its whole build](../hosts/two/setup/README.md). The entry stays rather than being deleted so the numbering below keeps the anchors that `README.md`, `host-setup.md`, `decisions.md` and both host READMEs link to.

## 2. Podman on `one`

**Deferred to Leap, 2026-10-25** — the owner's call; `management-plane.md` phase 13 now that `one` runs Leap. It is the Quadlet conversion in §3, with memory limits that rootless podman on OpenRC cannot enforce ([`management-plane.md`](management-plane.md) § *What rootless podman costs on OpenRC*), rather than a podman-compose conversion now and a second one at the migration. The rest of this section still holds for whenever it happens.

`one` is the right guinea pig — non-critical and fully described here.

**`two` got there first**, by accident of needing it: it runs rootless podman + podman-compose as `gavin`, with docker and containerd removed, for the `destiny-director` test deployment (stopped since 2026-10-25; the packaging stands). It is a much smaller sample than the torrents deployment — one bot and a Postgres, no VPN namespace sharing — but the packaging is real and verified for Alpine 3.24 `armhf` in [`hosts/two/setup/README.md`](../hosts/two/setup/README.md) step 1, including the `iptables`/netavark trap. Read that before doing this on `one`.

[`recovery.md`](recovery.md)'s bring-back commands are stock `docker compose`, and this conversion rewrites them for podman.

**The one thing not to get wrong:** gluetun and qBittorrent must stay in a shared network namespace or port forwarding breaks silently. See [port-forwarding.md](port-forwarding.md). The gluetun deployment will likely need to be rootful.

## 3. Immutable Leap — done

`one` and `three` moved to Leap 16.1 Immutable on 2026-11-18/20, and `zero` on 2026-12-13 (`management-plane.md` phase 12). `two` stays on Alpine. The move's reasoning is in `decisions.md` (§ *Every Leap Pi*, § *`zero` moves to Leap 16.1 Immutable*); what it left open is in the phase table and [`plans/zero-leap.md`](../plans/zero-leap.md). `sim/microos/` and `leap/` keep working names from the MicroOS era. What remains is Podman on `one`, then `zero` (phases 13 and 17).

**`two` doesn't migrate.** Its armv6 was the only thing forcing a Debian fleet: Arch ARM's `armv6h` froze Feb 2024, Alpine and Void are OpenRC/runit, Pi OS and DietPi are Debian. Leaving it out removes the constraint. It stays on Alpine with its own job — see [§5](#5-two--keep-it-as-the-lifeboat).

## 4. Encrypted data volume on `zero`

**Done, and still the policy.** `zero`'s array is LUKS-encrypted, and since 2026-12-17 both crypttab lines are `noauto` with no key file: every boot leaves it locked, and `server-unlock-arrays.yml` opens it from the owner's passphrase (`decisions.md` § *`zero` asks for its passphrase at boot*). On 2026-12-22 keyslot 0 was killed on both members and the key file deleted (`decisions.md` § *`zero`'s key file is deleted*), so keyslot 1 is the only key. `three`'s backup array is encrypted the same way, unlocked by hand.

What remains is phase 16 in [`management-plane.md`](management-plane.md): destroy any older header backup and take a new one, then settle the Immich start after an unlock. The reasoning, including why LUKS goes above bcache, is in `decisions.md` (§ *`zero`'s encrypted volume* and after).

### Tang — rejected

Tang exists to unlock without you, which is exactly what this design refuses: it is an at-rest key by another name, and all three Pis share one stack, so a same-stack tang protects nothing. The full argument is in `decisions.md` § *`zero`'s encrypted volume*.

## 5. `two` — keep it as the lifeboat

It doesn't join the Leap fleet, but it stays powered on with a defined job — one that suits a 700 MHz single-core box with 512 MB and no crypto acceleration.

The recurring problem here isn't compute, it's **being months away from a critical box with no way in when the network path dies** — which is exactly the emergency-mode failure in [recovery.md](recovery.md). `two` is the way in:

- **Serial console to `zero` and `one`** via USB-serial or GPIO UART (cross TX/RX, common ground, 3.3 V both ends; the Pi 5 has a dedicated debug UART connector). Run `ser2net` and you can watch `zero` boot and get a login prompt when it has dropped to emergency mode with no network. This alone justifies keeping it.
- **Power-cycle authority** — a Tasmota or Zigbee smart plug. Console plus the ability to actually reboot turns "bricked until I fly home" into a Tuesday.
- **Dead-man's switch** — pings the other two and reports to ntfy or healthchecks.io. A watchdog running on the box being watched is not a watchdog.
- **Boot-integrity monitoring** — the job that makes remote unlock defensible. Poll `zero` and `one` for three things and alert on any change:

  | Signal | Why |
  |---|---|
  | boot time (`/proc/uptime`) | a reboot is the cost of tampering with in-use storage — it is the detection channel |
  | hash of `/boot` | catches a modified initramfs or kernel planted for the *next* boot |
  | block devices present | catches a disk added or removed |

  The trust logic, which is why this is worth building rather than assuming: **a system that has not rebooted is still running the code you trust, so it can honestly measure the storage that would compromise its next boot.** Signal 2 is only meaningful while signal 1 says nothing has restarted — but when it does, it closes the swap-and-wait attack. Keep the known-good `/boot` manifest off-box; this repo is a fine home for it.

  Corollary: after an *unexplained* reboot none of this can be trusted, because a landed payload lies about its own hashes. That is the point at which the honest answer is to leave the volume locked until you are physically there.
- **Independent access path** — Tailscale or WireGuard, separate from cloudflared. Throughput will be poor (no crypto extensions, NIC shares a USB 2.0 bus) and that is irrelevant for a management shell.

**Stay on Alpine.** Diskless — running from RAM with the SD card read-only, committing only via `lbu commit` — would make the box whose entire purpose is surviving others' failures immune to SD-card corruption, and that matters more than package choice on the box everything else falls back to. (This sentence used to say "hardware whose card has had a decade to wear out". The *board* is that old; the card is not — see [decisions.md](decisions.md). The case for diskless is corruption-immunity on the lifeboat, which stands on its own; it is not a race against a worn-out card.) It is **planned, not done**: `two` is a `sys` install today, and it now holds a Postgres data directory that an unsynced diskless system would lose on power loss. See [decisions.md](decisions.md); the two are not obviously compatible and that is unresolved. Only switch to Raspberry Pi OS if tang becomes its job, since Alpine cannot provide it (decisions.md § *`zero`'s encrypted volume*).

**Do not put on it:** DNS/Pi-hole (household-critical on the oldest hardware and the most worn card, while you are unreachable), backups, a log sink (SD wear), or anything Node.js-shaped.

**None of the five jobs above exists yet.** What `two` actually runs today is `cloudflared`, `crond` and `sshd`. The `destiny-director` **test** bot and its Postgres are **stopped since 2026-10-25**, files kept ([#11](https://github.com/gsfernandes81/infra/issues/11)). While it ran it was on none of the lists above and broke no letter of them, but it was not lifeboat duty either, and it cost RAM and continuous SD writes. If these jobs get built they take precedence and the bot moves — settled in [decisions.md](decisions.md) so it is not re-argued under pressure.

`zero`, `one` and `two` sit in one stack, so the console and power-cycle roles are viable for `zero` and `one` — a short UART run and one smart plug. `three` is off-site in Singapore, out of those two roles' reach; its independent way in is Tailscale and its own tunnel. (That same colocation is what breaks the tang plan; see decisions.md § *`zero`'s encrypted volume*.)

## 6. Cloudflare tunnel tokens — no longer in person only

~~Rotate `zero`'s and `one`'s disclosed tunnel tokens~~ — done 2026-08-29, remotely, from mesh routes, as `management-plane.md`'s phase 2e; the record is in `decisions.md`.

## Not doing

Generating `/etc/fstab` from the repo (puts a generated file on the boot path) · adding `gavin` to `docker` (root-equivalent) · a NOPASSWD sudoers rule · switching the torrents deployment to WireGuard.
