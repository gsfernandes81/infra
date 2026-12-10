# SSH from a client

How a laptop or a phone reaches this fleet and the dev containers on it, and why each part is shaped the way it is. **The generated blocks in `~/.ssh/config` point here.** They used to carry this reasoning inline, which meant the dev-container explanation was written into every client config once per container — 484 lines to say 130 lines of configuration.

The configs themselves keep only what you need with a wedged connection in front of you. Everything that is background rather than emergency is here.

## One command writes all of it

```sh
cd ~/infra/ansible
ansible-playbook playbooks/client-home-ssh-config.yml
```

`-e container=dev` writes the hub's block and token alone — the one a new client needs.

Run it **wherever the client is** — the phone, or WSL on the laptop, where the same run also writes the Windows side. It reaches no host in the fleet; it writes files on the machine executing it. `ansible/README.md` is how to run it, including the flag for a container whose tunnel does not exist yet.

Three blocks land in `~/.ssh/config`, each edited in place on re-runs:

| Marker | Written by | Holds |
|---|---|---|
| `# BEGIN infra-fleet` | `client-home-ssh-config.yml` (its fleet half) → `templates/ssh-fleet-block.j2` | the four Pis: the tunnel, the tailnet where a box has an address, and for `zero`, `one` and `two` the LAN and the mesh; the tunnel's ProxyCommand is `~/.config/fleet/access-ssh` |
| `# BEGIN <alias>` | `client-home-ssh-config.yml` (its dev half, once per alias) → `templates/ssh-dev-block.j2` | `dev`, the hub; `or3-dev`, for the phone's vessel tunnel; and the others' old blocks until they are retired after the cutover |
| `# BEGIN infra-laptop` | `client-home-ssh-config.yml` (its laptop half) → `templates/ssh-laptop-block.j2` | `g14`, the tunnel to the laptop's llama-server, first in the file; not written on WSL |

Do not hand-edit between the markers. Change the template and re-run — a hand edit survives until the next run and then vanishes, which is the worst of both.

**The marker names the playbook, so renaming a playbook orphans its blocks.** The run after the 2026-08-29 rename found no block under the new marker and inserted a second one *below* the old, which ssh then never read past: on the phone, `ssh infra-dev` kept attaching `abduco` after the template had moved to the door, and that was only the change visible enough to notice — any edit since the rename to a keyword the old block also set reached the file and lost to the block above it. Each play now removes its block under the pre-rename marker (`ssh-client.yml`, `dev-client.yml`) before writing its own, and on the laptop's Windows side also the bare `# BEGIN infra-fleet` the Termux paste file used to carry. The paste file now uses the real marker, so a pasted block is adopted by the next run from WSL rather than shadowing it.

## Ordering: first value wins

`ssh` takes the **first** value it obtains for each keyword, so specific blocks go above wildcards and `Host *` stays last. This is the opposite of `sshd_config`, where `Match` blocks go last, and the two are easy to conflate.

Both playbooks therefore insert **before `Host *`** rather than appending. They used to insert at the top of the file, which is a stronger claim than the requirement and had a cost: the header a human wrote got pushed below the generated blocks, one block deeper per dev container provisioned. If `Host *` is absent the block appends, which is right for a file with no defaults section to lose to.

A note that must stay next to `Host *` belongs **inside** that block, indented, not above it — anything above it is separated from it by the next block a playbook inserts.

## The way in: `ssh dev`

**Since 2026-10-26 one alias reaches every dev container: `dev`, the hub** (`dev/README.md` § *The hub*). It has one route — the hub's tunnel → Access → the `dev-cloudflared` sidecar → the hub's sshd — and `dev-sh` is a second name for it.

| Alias | Route | Fails when |
|---|---|---|
| `dev` (and `dev-sh`) | the hub's tunnel → Access → the hub's sshd | its tunnel, its Access app, this client's token, Cloudflare, or the hub |

**The hub decides what a login runs, not the client.** Its sshd forces every session through `hub-door` (`dev/hub/sshd_config`, `ForceCommand`), and the client block is transport only — `HostName`, `User`, `ProxyCommand`, the host key and the identity. So:

| You run | You get |
|---|---|
| `ssh dev` | **the session menu over every container** — `Enter` on a container for its sessions (straight in while there is only one), `Enter` to attach or resume, `n` for a new one, `s` for a shell in that container, `Esc` back, `q` to leave |
| `ssh dev '<cmd>'` | the command, in the hub's `~` — `ssh dev ssh infra '<cmd>'` for a container, two rounds of quoting |
| `ssh -T dev` | a login shell in the hub, with no terminal |
| scp, sftp, Zed, `ssh -L/-R` | **nothing in a container** — the hub's sshd forwards nothing and its key in each container is `restrict`; a gap this layout opened and has not closed |

Each session the menu opens is a zmx session in its container, so it outlives the link: an ssh session from a phone dies at the lock screen, and the work must not. The door never locks you out: a menu that cannot run (too narrow a terminal, a broken release) says why and drops to a login shell in the hub, from which `ssh <container>` still works.

**Behind the hub, each container's own door is `dev-door`** (`dev/sshd_config`), which was `claude-sessions-door` until 2026-10-26 and opened the menu: now it runs a forwarded command as given — the hub's calls are forwarded commands — and gives anything else a login shell in `/workspace`.

### The old per-container blocks, kept until the cutover

`client-home-ssh-config.yml` still writes a block for `infra-dev`, `or3-dev`, `dd-dev` and `ds-dev` beside `dev`: **each reached that container over its own tunnel, and works only while the container still runs its old, pre-hub setup.** A container that has moved into `dev/compose.yaml` runs no connector — the base no longer carries cloudflared — so its old alias names a hostname with nothing behind it and fails at Cloudflare, which looks exactly like the container being down. Each block, and its import in the play, goes in the same commit that retires that container's old tunnel — **except `or3-dev`'s, which stays**: its hostname moves onto the hub's tunnel at move-in and keeps reaching or3-dev's own sshd, because the phone's `or3-tunnel` reverse forward to the vessel has to land there ([`dev/README.md`](../dev/README.md) § *The cutover from the old layout*). Until then this is how those aliases behave against a container that has *not* moved:

| You run | You get |
|---|---|
| `ssh <alias>` | that container's own claude-sessions menu, from before the hub (its door, `claude-sessions-door`) |
| `ssh <alias> 'git log'` | the command, in `~` — `ssh <alias> in-workspace git log` for the repo |
| `scp`, `sftp`, Zed, ansible | work, as against any sshd |
| `ssh -t <alias> in-workspace` | a login shell in `/workspace` |
| `ssh -N -L/-R …` | the forward, untouched — `-N` opens no session, so the door never runs |

**Before 2026-10-04** the main alias carried `RequestTTY yes` and `RemoteCommand in-workspace claude-sessions-door`, which made `ssh <alias> <cmd>` a client-side error (*cannot execute command-line and remote command*) and scp/sftp to it unreliable; `<alias>-sh` existed for both. A client not yet re-run still has that block and keeps working against an old-setup container: its `RemoteCommand` arrives at the forced door as a command, and the door runs it. `<alias>-sh` is kept as a name so tools that use it (`server-add-authorized-keys.yml`, or3's phone tunnel) need no change, and goes once nothing does.

### Break glass by hand — there is no third alias, and no port

**The `<alias>-lan` alias was dropped 2026-08-31 and the loopback port it reached on 2026-10-04.** The way in that survives a broken tunnel, Access application or token is `docker exec` on the container's host, through the host's own ssh:

```sh
ssh -t <host> 'cd ~/infra/dev && make shell'          # infra; one today, the project's host whichever it is
ssh -t <host> 'cd ~/infra/dev && make shell C=<c>'    # another container; C=hub for the hub
ssh -t <host> 'cd ~/infra/dev && make claude'         # the hub's menu, as ssh dev lands on it
```

`-t` because `make` sudos and sudo asks. `make shell` is `docker exec`, so it reaches a container with the hub down as well as the tunnel. A container that has not moved in yet is still its own repo's `make`.

**Why an alias was the wrong shape for it.** The generated block had `ProxyCommand ssh zero nc %h %p` with `zero` written in, because a client-side alias must name the host the container sits on — and that is the one fact a movable container does not have. A dev container is designed to move (`management-plane.md` § *Placement*), and the day one did, the rescue alias would have pointed at the wrong box: a break-glass path that fails only when you need it is worse than none, because you spend the outage trusting it.

**It was never a no-Cloudflare path anyway.** `Host <host>` is that box's own tunnel behind `cloudflared access ssh`, so a Cloudflare-wide outage takes the first hop with it. The paths that survive that are the LAN ones — `<host>-local`, below. An earlier version of this text claimed otherwise, and a comment that names the wrong failure is read at the moment there is no time to check it.

**There is no one-line form from a client any more.** The old `ProxyCommand='ssh zero nc %h %p' -p 2225` trick reached the published port; with nothing published, the host hop and `make shell` above are the whole of it.

## The fleet: named paths to each Pi

```
<host>                        the default path: today the same entry as <host>-cf
<host>-cf                     via that box's own cloudflared tunnel
<host>-ts                     over the tailnet, to the box's address; only for a box with one
<host>-local                  direct on the LAN; zero, one and two only
<host>-zero|-one|-two|-three  through another box, over the LAN; into zero, one or two
```

**`<host>` is a second name on the `-cf` entry, and that is what makes it movable.** The block writes `Host zero zero-cf` with the tunnel's `HostName` and `ProxyCommand`, and `Host zero-ts` with the tailnet address and no `ProxyCommand`. Everything that says `ssh zero`, the Ansible inventory included, follows whichever line carries the bare name.

**`-ts` is the way in that does not go through Cloudflare.** It works only while this client is on the tailnet. On the phone that means giving Tailscale Android's one VPN slot, which is the emergency way in (`decisions.md` § *Every box has two ways in*); off the tailnet, `ssh zero-ts` gives up after 10 seconds (`ConnectTimeout`). The addresses are `tailnet_addresses` in `ansible/group_vars/all.yml`, the one record of them. A box with no line there gets no `-ts` entry, and the play's last message names it. A box that joins gets its line from `tailscale ip -4`, then a re-run of the play.

**Moving the fleet off Cloudflare** is one edit to `ansible/templates/ssh-fleet-block.j2`: move `{{ h }}` from the `Host {{ h }} {{ h }}-cf` line to the `Host {{ h }}-ts` line, then re-run the play on each client. The bare name then means the tailnet, `-cf` still names the tunnel while it lasts, and no command or tool that says `ssh <host>` changes. A box with no tailnet address would be left with no bare name, so every box needs its line in `tailnet_addresses` first. The jump aliases (`*-zero` and the rest) use `ProxyJump <host>`, so they follow the bare name too.

**Why the mesh exists.** On 2026-08-23 `two`'s tunnel was stopped while it was the only configured route to it. There was no `two-zero` to fall back to and no key on zero or one that reaches it, so the box was unreachable until a ProxyCommand was assembled by hand under pressure. `zero`, `one` and `two` are now each reachable through each of the others.

**`three` has no LAN aliases.** It is the off-site backup, on DHCP, so no fixed LAN address names it: the block writes no `three-local`, `three-zero`, `three-one` or `three-two`. `ssh three` reaches it through its tunnel, and `ssh three-ts` over the tailnet. From `three`'s own network, `ssh -o HostKeyAlias=three gavin@<address>` reaches it directly and checks the same host key; on `three`, `ip -4 -br addr` prints the address. `zero-three`, `one-three` and `two-three` go through `three` to the others, so they work only while `three` is on their LAN.

`HostName` on the `-zero|-one|-two|-three` aliases is resolved **on the jump host**, so those are LAN addresses as it sees them.

## The fleet's gate: one token per client, never expiring

Each Pi's ssh hostname sits behind an Access application, `fleet ssh <host>`, and all three link one reusable policy, `fleet ssh service tokens`, which admits each client's own `fleet-<client>` service token. All three were gated on 2026-10-25, one host per run of `server-create-fleet-ssh-access.yml`; `-e host=<host> -e remove=true` opens one again.

**Each box's tunnel alias runs `~/.config/fleet/access-ssh`.** That script loads `~/.config/fleet/token` into the one `cloudflared` it starts, as the dev containers' ProxyCommand does. Without a whole token it prints a warning naming the fix and connects without one. That works on a host not yet gated, and on a gated host Cloudflare refuses with `websocket: bad handshake`, below the warning. The dev containers' ProxyCommand stops instead; the fleet's does not, because a client that has not caught up should still reach a host that is not gated, and this is the way in when everything else is broken.

**The token never expires.** Cloudflare's default lifetime is one year, which would shut every client out of every Pi at once, a year after minting. The client play mints with `duration: forever`, reads the token back, and writes no file unless Cloudflare reports `forever`; the server play refuses to admit any fleet token that expires.

On Windows the ProxyCommand is `cf-access-fleet.cmd`, the dev containers' wrapper shape (*Windows has no `sh`*, below). The laptop's `-s24` aliases run the **phone's** copy of the script, so the phone's token is the one the gate sees, and the phone has to have run the client play first.

A new client runs `client-home-ssh-config.yml`. If the policy exists, its token joins it in the same run and every gated host admits it at once.

### The jump rules, and what they depend on

`ProxyJump` since 2026-08-23: every host sets `AllowTcpForwarding yes` with `PermitOpen` scoped to exactly the fleet's LAN addresses on port 22 (`hosts/*/system/sshd-infra.conf`, and `three`'s under `hosts/three/leap/system/`). Verified live in both directions on `zero`, `one` and `two`, and with a negative test that a destination outside the list is refused.

**If that drop-in is ever removed**, `ProxyJump` fails with *administratively prohibited* and these revert to `ProxyCommand ssh <host> nc %h %p`, which uses a session channel the setting does not govern. That is what they were until that date, and it works with no server-side change at all. Worth knowing during a rescue.

`*-zero` matches an alias **ending** in `-zero`, which is why no dev-container alias is caught by it and nothing has to exclude them.

### `two` gets ChaCha20 first

`two` is an ARM1176 with no AES acceleration, where software AES is both slower and exposed to cache-timing side channels. Ordered, not pinned — AES-GCM stays available, so this rescue path cannot fail closed.

## One host key per box, and per container — not per path

Without a shared `HostKeyAlias`, each route keeps its own `known_hosts` entry. A rarely-used path then has no stored key and simply prompts you to accept whatever it is handed — during a rescue, which is exactly when you are least likely to check.

**Every path to a box, `-cf` and `-ts` included, checks its key under the box's name**, the name the bare alias was already checked under before those two existed. So the run that adds them moves no `known_hosts` entry: `ssh zero` checks the key it always did, and the first `ssh zero-cf` or `ssh zero-ts` checks that same key and asks nothing, because it is the same sshd. A prompt, or a changed-key warning, on either is not expected: stop and find out why before accepting anything. The same holds when the bare name moves to `-ts`.

A container's key lives in a docker volume and survives rebuilds, so every route to it meets the same key. **The hub's is in its `hub-state` volume**, which `make down-volumes` drops: after that, `ssh dev` meets a new key and refuses it, correctly — expect it then, and only then. To clear one: `ssh-keygen -R <alias>`.

## Compression, and which end turns it on

Metering, not comfort. The client is the end of the session that holds claude's plaintext output, which is text and compresses hard, and it is compressed before it is encrypted — so what crosses the phone's radio is the smaller thing.

**The client is the half that turns it on.** sshd already permits it by default and `dev/hub/sshd_config` — the end of the phone's session since 2026-10-26 — says so out loud, as `dev/sshd_config` does, but ssh's own default is `no` and nothing is negotiated unless both ends offer it. On a break-glass session from the LAN it costs a little CPU on a Pi for no metered link, which is not worth a second `Host` block to avoid; a rescue session is not where you tune throughput.

## Multiplexing

The first connection stays open and later ones reuse it, so a run of commands pays TCP and auth setup once.

**Keyed by alias (`%n`), not by host.** `%C` and the usual `%r@%h:%p` both hash the *resolved* address, so `zero-one` and `zero-local` would share one socket — and a rescue path that silently reuses a working direct connection is not a test of anything.

**Omitted on Windows.** Win32-OpenSSH has never implemented multiplexing; setting it there fails with `getsockname failed: Not a socket`, which reads like a network fault and is not one. The playbook renders the Windows copy without it.

`~/.ssh/cm/` must exist or every multiplexed connection fails with an opaque `unix_listener: cannot bind`. The play creates it.

## The phone as a jump host — Windows only

The `-s24` aliases have the laptop reach the fleet **through the phone**, over a USB cable. This exists for the ship: the laptop has no internet, the phone does.

- `adb forward` runs as a **side effect** of `Match host s24 exec "adb forward …"`. ssh evaluates a `Match exec` while parsing, including when resolving a jump host, so the forward exists before s24 is dialled and `ssh zero-s24` is one command rather than two. If the phone is not attached, adb exits non-zero, the block does not apply, and you get a plain connection refused on `127.0.0.1:8022` — the right error, naming what is missing.
- **The targets are tunnel hostnames, not LAN addresses**, and that is the point: every byte of egress happens on the phone, which is the only one with a network. So the phone runs its fleet script (*The fleet's gate*, above), which runs `cloudflared` with the phone's token, exactly as the mesh aliases have their jump host run `nc`. Not `ProxyJump`, which would open a raw TCP connection to `ssh-zero.gsrpi.uk:22` where nothing is listening — an `ssh://` ingress is not raw TCP at the edge.
- `127.0.0.1`, **not** `localhost`. ssh resolves `localhost` to `::1` first and `adb forward` binds IPv4 only, so the name gives `kex_exchange_identification: Connection refused` while `adb forward --list` shows the forward plainly up.
- **From WSL it cannot work**, and that is not an oversight to fix later: WSL2 has its own network namespace, so the forward Windows creates binds a loopback WSL cannot see — and `adb` is a Windows binary regardless. Rendering these aliases there would give WSL four addresses that resolve and never connect. From the phone it is pointless: `s24` would be its own sshd over loopback.
- `s24_user` is Android's uid for the Termux app and **changes if the app is reinstalled**. If `ssh s24` starts refusing, check that first.

## The service token, and where it is allowed to live

The hub and `or3-dev` — and, until the cutover, every old per-container tunnel — sit behind a Cloudflare Access application admitting service tokens, one per client. The client holds it at `~/.config/<alias>/token`, mode 600, and the `ProxyCommand` sources it:

```
ProxyCommand sh -c 'if [ -r ~/.config/<alias>/token ]; then . ~/.config/<alias>/token; exec cloudflared access ssh --hostname %h; fi; echo "<alias>: no Access token at … - run …" >&2; exit 1'
```

(abbreviated; the real line names absolute paths and the exact run). **The ssh block and the token are separate, and the block does not need the token to be written.** A client gets a block for every container in the registry, up or not; one without a token says so on `ssh <alias>` and stops **before `cloudflared` starts** — never falling through to Access's browser login, which these apps do not admit (service tokens only) and which is no use from Termux anyway. The split is in the playbook too, as tags:

```sh
ansible-playbook playbooks/client-home-ssh-config.yml --tags ssh      # every block, no prompts
ansible-playbook playbooks/client-home-ssh-config.yml --tags access   # tokens only
```

So the secret is in the environment of exactly one short-lived `cloudflared` and nothing else. Three places it deliberately does **not** go:

- **not `set -gx` in fish's `conf.d`** — that puts a live credential in the environment of every process the account starts, for one command that runs when you ssh.
- **not in the `ProxyCommand`** — a secret on a command line is a secret in `ps` output and in shell history.
- **not in `~/.ssh/config`** — that file is routinely pasted, diffed and shared when something is wrong with it.

The file is POSIX `sh`, because `ProxyCommand` runs under `/bin/sh` whatever your login shell is. fish syntax there fails with a message about `set` that names neither the file nor ssh.

**Nothing is typed.** Since 2026-10-04 the play mints this client's own service token over the Cloudflare API — named `<alias>-<client>`, added to the container's Access policy, written straight to the file — using the API token at `~/.config/cloudflare/api-token` (`ansible/README.md` § *The Cloudflare API token*). A lost laptop is one token to delete in Zero Trust → Access → Service credentials; no other client notices.

Re-running leaves an existing file alone. `-e replace_token=true` rotates this client's token and rewrites the file; delete and recreate is refused by Cloudflare while a policy references a token, and is never needed.

## Windows has no `sh`

Every POSIX client loads the token in one `ssh_config` line. Win32-OpenSSH cannot, and the two shortcuts that close the gap are both refused — a `--service-token-secret` flag puts a live credential in the process list, and `setx` puts it in the environment of every process the account starts.

So the load-then-exec becomes `%USERPROFILE%\.ssh\cf-access-<alias>.cmd`, generated from `ansible/templates/cf-access.cmd.j2`. It `setlocal`s, reads the two values off `findstr`'s **stdout** (not its argv, which is the half a process list shows), and runs the Windows `cloudflared`. Same guarantee, spelled for the shell that is actually there. Batch has no `exec`, so cloudflared is a child of the wrapper rather than a replacement for it — two processes per session, which is the cost.

**The wrapper is CRLF and ASCII-only, and both are load-bearing.** cmd.exe seeks by byte offset between commands in a batch file and miscounts on an LF-only one, resuming mid-line and running fragments of the comments as commands; and it reads the file in the console codepage, so an em dash arrives as several bytes of something else. `_client-dev-ssh.yml` writes it with `newline_sequence: "\r\n"`.

**The laptop's `ssh_config` is the opposite on endings — LF — and ASCII like the wrapper.** Both plays convert it to LF before any `blockinfile` touches it — and the client's own `~/.ssh/config` too, on every client, the phone included; on the laptop's WSL side it turned out to be CRLF as well. It matters because `blockinfile` finds its block by comparing each line to the marker plus `os.linesep`, `"\n"` under WSL. Once anything has saved the file as CRLF, no marker matches: the next run writes a second block *under* the first, the pre-rename removals find nothing, and ssh reads the stale copy — first value wins. LF is the only ending `blockinfile` can write from WSL, and Win32-OpenSSH reads it fine, so the whole file goes to LF rather than round-tripping. The conversion is `grep` then `sed`, not `replace`, which opens files with universal newlines and never sees a `\r`. `--check` cannot convert, so on a CRLF file its diff shows a second block that the real run will not write, and the run says so. The generated blocks are ASCII because that file is opened and edited under a Windows codepage, where `—` and `─` arrived as several characters of something else; each play refuses a template with anything outside printable ASCII. **Your own lines are yours:** the plays convert their endings but never rewrite their text, so a hand-kept header drawn with box characters stays that way until you redraw it.

**`IdentityFile` and `IdentitiesOnly` appear only if that client has the key.** With `IdentitiesOnly yes`, ssh offers an agent key only when its public half matches a named file — so on a client whose key lives in an agent and never on disk, naming a missing file leaves ssh nothing to offer and you get `Permission denied (publickey)`. The two sides of the laptop are checked separately, because `~` in WSL is not `C:\Users\gavin`.

**The Windows token's permissions are printed, not asserted.** `/mnt/c` is drvfs and carries no Unix mode, so `mode: "0600"` there either fails or silently does nothing, and a task that pretends to have set a mode is worse than one that does not try. What protects that file is the NTFS ACL `C:\Users\gavin` hands down. The play runs `icacls` through WSL interop and shows you the result; it does not judge it, because nothing in the control plane can see that laptop to calibrate the check against.

**WSL needs its own Linux `cloudflared`.** `command -v cloudflared` will not find `cloudflared.exe`, and the POSIX `ProxyCommand` runs under WSL's `/bin/sh`, not under Windows.

## The laptop: a tunnel to its llama-server

`clients/emacs/` gets code completion from a llama-server on the laptop (`G14-GS`, Windows), behind llama-swap, which starts the one a request names, and asks for it at `127.0.0.1:8080`. On the phone, `ssh g14` puts the laptop's `127.0.0.1:8080` there: it authenticates, opens the forward, and goes to the background. `ssh -O check g14` says whether it is up, and `ssh -O exit g14` takes it down. With the tunnel down, Emacs shows no suggestions and no error; they appear again once it is up.

**Why ssh and not the LAN address.** The laptop and the phone share Wi-Fi nobody here controls. Anyone on it can take the laptop's address, by IP or by mDNS name, after knocking the laptop off the network. ssh checks the laptop's host key before it sends anything, so that impostor gets a refused connection and nothing else: no prompt, no API key, no login. The host key is **pinned** in `~/.ssh/known_hosts.g14`, written by the play from the value in `_client-laptop-ssh.yml`, rather than learned on first connect, when the first answer could already be the impostor. A reinstalled laptop has a new key: update that value and re-run.

**The block is first in the file**, unlike the others, which sit above `Host *`. ssh takes the first value it reads, so a `Host *`, `Match` or `Include` above the block would override the pin without a word; nothing above it, nothing can. The play moves a block it finds lower down. It uses `~/.ssh/id_ed25519`, the key the phone already has.

**The address is `10.1.0.125`**, and `ssh -o HostName=<ip> g14` reaches it at another. `G14-GS.local` would survive a new address, but nobody has yet shown that Termux resolves `.local` names.

**The laptop's side, set up by hand on 2026-11-01** (Windows is not an Ansible target):

- Windows' own OpenSSH server, the optional feature, started at boot.
- Port 22 open only from the Wi-Fi adapter's local subnet, on any network profile, by a rule named `sshd-lan`. The installer's rule, which allowed any address on Private networks, is disabled.
- `PasswordAuthentication no` and `KbdInteractiveAuthentication no` at the top of `C:\ProgramData\ssh\sshd_config`, where they win over the `Match` block below.
- The phone's key in `C:\ProgramData\ssh\administrators_authorized_keys`, as `restrict,port-forwarding,permitopen="127.0.0.1:8080" ssh-ed25519 …`, with the file's access cut to Administrators and SYSTEM, without which sshd ignores it. That key opens the one forward and nothing else: no shell, no other port. The account is an administrator, and Windows' sshd reads an administrator's keys from that file only, which needs elevation to edit; a key in the user's own `.ssh` would let any program running as the user grant itself an elevated login.
- `AllowTcpForwarding local` at the top of `sshd_config`. `port-forwarding` on the key line allows remote forwards as well, and a remote forward is a listener on the laptop's loopback; this refuses them. `permitlisten="none"` on the key line was tried first and made sshd reject the key outright.

**On the phone, two things about Android.** It stops a backgrounded Termux after a while, and the tunnel with it: `ssh g14` again brings it back, and `termux-wake-lock` keeps Termux running. And Termux's ssh cannot move a control socket into place atomically, so if a stale one is in the way it carries on without one. The tunnel then works, but `ssh -O check g14` says nothing is running and `ssh -O exit g14` cannot stop it. Find its pid, kill that pid, and `rm ~/.ssh/cm/g14-gavin`.

**WSL needs no tunnel.** It runs on the laptop and reaches llama-swap through the NAT gateway (`LLAMA_BASE_URL` in `clients/emacs/README.md`), so the play writes no `g14` block there. That path needs llama-swap to listen beyond `127.0.0.1`, which is its default. The tunnel works either way, because it ends at the laptop's own loopback; keeping port 8080 shut to the Wi-Fi is a firewall rule on the laptop.

Proved before it landed against a throwaway sshd set up the same way: the forward came up and answered, a second `ssh g14` was harmless, `-O check` and `-O exit` worked, a forward to another port was refused by the server, and a different host key on the same address failed with `REMOTE HOST IDENTIFICATION HAS CHANGED` and opened nothing.

## Letting a new client in

Two halves. The ssh block and the service token are things a client *holds*; `client-home-ssh-config.yml` writes those. The key that admits it is a fact about the **hub** — since 2026-10-26 the only sshd a client reaches — and lives in `~/.dev-secrets/authorized_keys` on zero:

```sh
ansible-playbook playbooks/server-add-authorized-keys.yml -e client_pubkey_file=~/laptop.pub \
  -e containers='["dev"]'
```

`-e containers='["dev"]'` because the play's default list, `infra-dev` and `or3-dev`, predates the hub. `dev` fits its convention as it stands — secrets in `~/.dev-secrets`, reached over `dev-sh` — so the host-side append and the refresh below both work unchanged. The hub's first key, the control node's own, is written by `server-create-dev-container.yml -e container=dev`.

`Permission denied (publickey)` with a key visible in `ssh -v` means the client half is right and this one has not been run.

**It does not restart anything, and must not.** Each entrypoint — the hub's and every dev container's — copies the `authorized_keys` out of its read-only secrets mount at start-up, and `sshd_config` names that copy, so the play refreshes the copy over the `-sh` alias. Restarting sshd would be the wrong tool: sshd is **exec'd as PID 1**, so restarting it restarts the container — and in a dev container every detached session goes with it. It is also unnecessary — sshd reads `AuthorizedKeysFile` on each authentication attempt, not at start-up.

**The refresh cannot drop the hub's key from a dev container**: the entrypoint writes that key to its own file, `~/.ssh/authorized_keys.hub`, which `sshd_config` reads beside the copy the refresh overwrites. A moved-in container is not reached by the refresh anyway — its old `-sh` alias names a tunnel with no connector, so that step reports it could not refresh, and the key lands at the container's next start.

`dd-dev` and `ds-dev`, on their old setup, are excluded: their drop-in names its own `AuthorizedKeysFile` and serves the host account's keys, so add the key to `gavin`'s `~/.ssh/authorized_keys` on zero for those.

## The dev containers' second door

`ssh-zero-dev-dd.gsrpi.uk` and `ssh-zero-dev-ds.gsrpi.uk` are rules on **zero's** host tunnel pointing at those containers' loopback ports. Beside the hub — and, before it, beside each container's own connector — they are a second door to each, with a different trust story.

No client alias points at them. `dd-dev` and `ds-dev` are not running, and since 2026-10-26 neither gets a connector of its own: both move into `dev/compose.yaml` behind the hub at the cutover, and are reached by `ssh dev` like every other container. An alias for the old door would name a hostname with nothing behind it, which fails exactly like a container being down.

Dropping the alias did not close the door. Closing it meant editing `hosts/zero/system/cloudflared-config.yml` and cycling zero's connector from a mesh route, since `ssh-zero.gsrpi.uk` **is** the tunnel being cycled; that was [`management-plane.md`](management-plane.md)'s phase 2i, done by the owner on 2026-10-25.

`ssh-zero-dev-or3` was already dead when its alias went: the ingress rule came off in `7bb2075`, so the alias named a hostname with no route behind it — which fails exactly like the container being down.
