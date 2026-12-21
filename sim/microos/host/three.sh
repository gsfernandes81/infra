# shellcheck shell=bash
# shellcheck disable=SC2034,SC2054  # read by run-host.sh; commas belong to qemu
# three's stand-ins for sim/microos/run-host.sh; sourced, never run.
#
# three's tunnel config has been tracked since the visit, so run-host.sh gives it a moved
# box's stick, with tunnel credentials and syncthing-three's .env. After the first boot
# and the setup play, the hooks below do what the visit did next: put a tunnel in place as
# server-create-host-tunnel.yml and install-system-file would, format the drive with
# make-backup, and unlock it with the README's own command.

# zero's three values in three's files, swapped for the run's own (sim_migrate's pull setup):
# zero's host key, which the runner's stand-in for zero answers with (zero-known-hosts);
# zero's restore key, which the stand-in reads its backups back with
# (restore-authorized-keys); and zero's tailnet address, which is both where three's pull
# connects (backup-ssh-config) and where a restore must come from (from=). qemu's host
# address on this network is both: the VM reaches the runner there, and the runner's
# connections into the VM arrive from it. Everything else in the files is the tracked
# text, as the box carries it.
rm -f zero-host zero-host.pub restore-key restore-key.pub
ssh-keygen -q -t ed25519 -N '' -C 'sim zero host' -f zero-host
ssh-keygen -q -t ed25519 -N '' -C 'sim zero restore' -f restore-key
zero_addr=$(sed -n 's/^[[:space:]]*HostName //p' "$repo/hosts/three/leap/system/backup-ssh-config")
# Each key is swapped as the file holds it, the placeholder before zero's values were
# committed on 2026-11-20 and zero's real key since: the host key is what follows `zero` on
# known_hosts' one line, the restore key what follows the options on authorized_keys' one.
zero_host_key=$(awk '$1 == "zero" { $1 = ""; sub(/^ /, ""); print }' "$repo/hosts/three/leap/system/zero-known-hosts")
zero_restore_key=$(grep '^restrict,' "$repo/hosts/three/leap/system/restore-authorized-keys" | sed 's/^.*" //')
[ -n "$zero_host_key" ] && [ -n "$zero_restore_key" ] && [ "$zero_host_key" != "$zero_restore_key" ] ||
	{ echo "FAIL could not read zero's host key and restore key out of three's files"; exit 1; }
declare -A standin=(
	["$zero_host_key"]="$(cut -d' ' -f1,2 zero-host.pub)"
	["$zero_restore_key"]="$(cat restore-key.pub)"
	["$zero_addr"]=10.0.2.2
)

# three has no static address: it takes whatever DHCP gives it. So its network here is
# qemu's own default, not the UK's subnet, and the address it must answer on is the lease,
# the first one qemu's DHCP hands out. Both forwards then lead to it, and "static" in
# run-host.sh's names means this address.
sim_net=10.0.2.0/24
sim_gateway=10.0.2.2
sim_dns=10.0.2.3
sim_address=10.0.2.15
sim_dhcp_address=$sim_address

tunnel_id=3a3a3a3a-0000-4000-8000-000000000003

# SIM_VARIANT=migrate (microos-sim.yml's second three job) sets the box back to the three of
# 2026-11-18, with its array under the old names and the push's layout, then runs the
# README's rename on it (sim_migrate, below), instead of make-backup on a blank drive and the
# pull. Both end with the same checks of the unlocked array and of the box.
variant=${SIM_VARIANT:-fresh}

fail_or_skip() {
	if [ -n "${GITHUB_ACTIONS:-}" ]; then echo "FAIL $*"; else echo "SKIP $*"; fi
}

# syncthing-three requires no name from .env; anything asked for gets a made-up value.
standin_env() { openssl rand -hex 16; }
deployments=(syncthing-three)
carried=()
volumes=()

# The WD Red, new and blank, on USB as the Argon's bridge puts it. Its size is how the
# hooks find it on the box; make-backup formats it there.
drive_bytes=$((1536 * 1024 * 1024))
make_disks() {
	truncate -s "$drive_bytes" backup.img
	echo "a blank $((drive_bytes / 1024 / 1024))M drive for the array"
}
disk_args=(
	-drive file="$PWD/backup.img",if=none,id=backup,format=raw
	-device usb-storage,bus=xhci.0,drive=backup
)

luks_password=$(openssl rand -hex 12)

# The unlock, exactly as hosts/three/leap/README.md § Unlocking gives it, typed at a
# terminal: unlock.py answers sudo's prompt and then systemd's. `sim_unlock mirror` is the
# same command under the names the array had before the rename (the migrate variant).
sim_unlock() {
	local name=${1:-backup}
	if SIM_SUDO_PW=$password SIM_LUKS_PW=$luks_password python3 -I "$here/host/unlock.py" \
		-i key -p "$(cat port)" -o StrictHostKeyChecking=no -o UserKnownHostsFile=known \
		-o BatchMode=yes gavin@127.0.0.1 \
		-- "sudo systemctl start systemd-cryptsetup@$name.service; and sudo systemctl start media-$name.mount" \
		> unlock.log 2>&1; then
		echo "PASS the README's command unlocks and mounts the array"
	else
		echo "FAIL the README's command did not unlock the array:"
		tail -n 15 unlock.log | sed 's/^/    /'
	fi
	# The mount starts Docker, and the first run saw the next new ssh connection fail as it
	# did (exit 255). So the first attempt's own words are kept, ssh is waited for and how
	# long it was away reported, and if it never returns the console shows the firewall and
	# Docker's start.
	echo "the first ssh after the unlock: $(ssh -i key -p "$(cat port)" -o StrictHostKeyChecking=no \
		-o UserKnownHostsFile=known -o BatchMode=yes -o ConnectTimeout=5 gavin@127.0.0.1 true 2>&1 &&
		echo answered || true)"
	if ! wait_gavin static; then
		echo "the console's view of the firewall and Docker after the unlock:"
		python3 -I "$here/serial-login.py" serial.sock "$root_password" "$(cat <<'DIAG'
firewall-cmd --state; firewall-cmd --get-active-zones; firewall-cmd --list-all
nft list ruleset | head -n 120
journalctl -b --no-pager -u docker -u firewalld | tail -n 60
ss -tlnp | head -n 20; systemctl --no-pager status sshd | head -n 12
DIAG
)" || tail -n 60 serial.log
		return 1
	fi
}

sim_after_setup() {
	local dev
	echo "===== three's tunnel, as server-create-host-tunnel.yml and install-system-file leave it"
	# Stand-in credentials, and a config in the shape of every host's, then the start the
	# README gives once the config is in place.
	if ! { printf '%s\n' "$password"; cat <<TUNNEL; } | ssh_as gavin@127.0.0.1 "sudo -S -p '' bash -s" 2>&1 | sed 's/^/    /'; then
set -e
install -d -m 755 /etc/cloudflared
( umask 077; printf '{"AccountTag":"sim","TunnelSecret":"c2lt","TunnelID":"$tunnel_id"}\n' > /etc/cloudflared/three.json )
printf '%s\n' 'tunnel: $tunnel_id' 'credentials-file: /etc/cloudflared/three.json' \
	'metrics: 127.0.0.1:20241' 'ingress:' '  - hostname: ssh-three.sim.invalid' \
	'    service: ssh://127.0.0.1:22' '  - service: http_status:404' > /etc/cloudflared/config.yml
systemctl start --no-block cloudflared
TUNNEL
		echo "FAIL could not put the stand-in tunnel in place"
	fi
	sleep 5
	if printf '%s\n' "$password" | ssh_as gavin@127.0.0.1 \
		"sudo -S -p '' systemctl show -p ActiveState --value cloudflared" | grep -qE '^(active|activating)$'; then
		echo "PASS cloudflared starts once its config is in place"
	else
		echo "FAIL cloudflared did not start once its config was in place"
	fi

	if [ "$variant" = migrate ]; then
		sim_migrate
		return 0
	fi
	echo "===== the array, made by make-backup and unlocked as the README says"
	dev=$(ssh_as gavin@127.0.0.1 "lsblk -dnbro NAME,SIZE" | awk -v s="$drive_bytes" '$2 == s { print "/dev/" $1 }' || true)
	echo "the blank drive is ${dev:-not found}"
	# The script under test, not the box's checkout, which is main's until the deploy stage.
	ssh_as gavin@127.0.0.1 "cat > /tmp/make-backup" < "$repo/hosts/three/leap/make-backup" ||
		echo "FAIL could not copy make-backup to the box"
	if { printf '%s\n' "$password" "$dev" "$luks_password" "$luks_password"; } |
		ssh_as gavin@127.0.0.1 "sudo -S -p '' bash /tmp/make-backup $dev" > make-backup.log 2>&1; then
		echo "PASS make-backup made the array"
	else
		echo "FAIL make-backup could not make the array"
	fi
	sed 's/^/    /' make-backup.log
	if { printf '%s\n' "$password" "$dev"; } |
		ssh_as gavin@127.0.0.1 "sudo -S -p '' bash /tmp/make-backup $dev" > make-backup-again.log 2>&1; then
		echo "FAIL make-backup erased a drive that already holds the array"
	elif grep -q 'not new\|backup-luks exists' make-backup-again.log; then
		echo "PASS make-backup refuses a drive that is not new"
	else
		echo "FAIL make-backup refused for another reason: $(tail -n 1 make-backup-again.log)"
	fi
	# A FAIL is already printed; returning keeps the run from dying silently under set -e.
	sim_unlock || return 0
	as_root three-unlocked.sh first
}

# ── the migrate variant: the README's rename, run on three as it was ─────────
# three's array was made on 2026-11-18 under the old names, with the push's layout, by the
# tree as it stood before the pull's first commit: old_commit, the parent of a9d8f7f. Its
# files, make-mirror and syncthing-three's compose file are fetched from there, so the box
# the rename runs on is the one the owner has, not a guess at it.
old_commit=7ff5b90f0e5b898bfaad77086f6010eb193cac81

# One fish block of hosts/three/leap/README.md, as the owner copies it: the fenced block
# whose first line is the comment `# <label>, ...`, less the list's indentation.
readme_block() {
	awk -v label="# $1," '
		/^ *```fish$/ { infence = 1; ind = index($0, "`") - 1; buf = ""; want = 0; next }
		infence && /^ *```$/ { infence = 0; if (want) { printf "%s", buf; exit } next }
		infence { line = substr($0, ind + 1); if (buf == "" && index(line, label) == 1) want = 1; buf = buf line "\n" }
	' "$repo/hosts/three/leap/README.md"
}
# Runs a block on the box as gavin, in fish, as pasted after `ssh three`, and keeps its
# output in <label>.log for the checks after it.
run_block() {
	local label=$1 log=${2:-$1}
	log=${log// /-}.log
	readme_block "$label" > block.fish
	if [ ! -s block.fish ]; then
		echo "FAIL the README has no block '$label'"
		: > "$log"
		return 1
	fi
	echo "-- the README's $label: $(head -n 1 block.fish | cut -c3- | cut -c1-110)"
	ssh_as gavin@127.0.0.1 fish < block.fish > "$log" 2>&1
	sed 's/^/    | /' "$log" | head -n 60
	# A long output is cut above; whatever refused or failed in it is shown whole.
	[ "$(wc -l < "$log")" -le 60 ] ||
		grep -nE 'refus|fail|FAIL|rror|denied|No such|not found|ROLL' "$log" | grep -v 'post-install checks: ok' | sed 's/^/    ! /' | head -n 30
}
expect_in() { # <log> <text> <what it proves>
	if grep -qF -- "$2" "$1"; then echo "PASS $3"; else echo "FAIL $3: no '$2' in its output"; fi
}
as_root_sh() { printf '%s\n' "$password" | ssh_as gavin@127.0.0.1 "sudo -S -p '' sh -c '$1'"; }
sim_reboot() {
	local before after
	before=$(ssh_as gavin@127.0.0.1 cat /proc/sys/kernel/random/boot_id)
	"$@" || true
	sleep 30
	wait_gavin static || return 1
	after=$(ssh_as gavin@127.0.0.1 cat /proc/sys/kernel/random/boot_id)
	if [ "$before" != "$after" ]; then echo "PASS the box rebooted"; else echo "FAIL the box did not reboot"; return 1; fi
}

# The old tree, as a tarball for three-migrate.sh: the files only the old tree has, and its
# crypttab and fan script, in install/; the live paths of the files only the new tree has,
# in remove; the old fstab line, make-mirror and syncthing-three's compose file.
migrate_tree() {
	local f n p
	git -C "$repo" cat-file -e "$old_commit^{commit}" 2> /dev/null ||
		git -C "$repo" fetch -q --depth=1 origin "$old_commit" || return 1
	rm -rf old old.tar && mkdir -p old/install
	for n in $(git -C "$repo" ls-tree --name-only "$old_commit" hosts/three/leap/system/ | sed 's:.*/::'); do
		# The UK's static profile is not the rename's to put back, and on this box it would
		# take the network off DHCP at the next boot.
		[ "$n" = wired.nmconnection ] && continue
		if [ ! -e "$repo/hosts/three/leap/system/$n" ] || [ "$n" = crypttab ] || [ "$n" = argon-fan ]; then
			git -C "$repo" show "$old_commit:hosts/three/leap/system/$n" > "old/install/$n" || return 1
		fi
	done
	: > old/remove
	for f in "$repo"/hosts/three/leap/system/*; do
		n=${f##*/}
		git -C "$repo" cat-file -e "$old_commit:hosts/three/leap/system/$n" 2> /dev/null && continue
		p=$(sed -n 's/^# infra-path:[[:space:]]*//p' "$f")
		echo "$p/$(sed -n 's/^# infra-name:[[:space:]]*//p' "$f")" >> old/remove
	done
	git -C "$repo" show "$old_commit:hosts/three/leap/fstab.append" > old/fstab.append &&
		git -C "$repo" show "$old_commit:hosts/three/leap/make-mirror" > old/make-mirror &&
		git -C "$repo" show "$old_commit:deployments/syncthing-three/compose.yaml" > old/compose.yaml &&
		tar -C old -cf old.tar . || return 1
	echo "the old tree's own files: $(ls old/install | tr '\n' ' ')"
	echo "the new tree's own files, removed: $(tr '\n' ' ' < old/remove)"
}

sim_migrate() {
	local dev sha guest want have
	set +e
	echo "===== three as it was on 2026-11-18, from the tree at $old_commit"
	if ! migrate_tree; then
		echo "FAIL could not read the old tree from git"
		return 0
	fi
	ssh_as gavin@127.0.0.1 "cat > /tmp/sim-old.tar" < old.tar
	as_root three-migrate.sh regress
	sim_reboot as_root_sh 'systemctl reboot' || return 0

	echo "-- the array, made by the old make-mirror and unlocked by the old command"
	dev=$(ssh_as gavin@127.0.0.1 "lsblk -dnbro NAME,SIZE" | awk -v s="$drive_bytes" '$2 == s { print "/dev/" $1 }' || true)
	ssh_as gavin@127.0.0.1 "cat > /tmp/make-mirror" < old/make-mirror
	if { printf '%s\n' "$password" "$dev" "$luks_password" "$luks_password"; } |
		ssh_as gavin@127.0.0.1 "sudo -S -p '' bash /tmp/make-mirror $dev" > make-mirror.log 2>&1; then
		echo "PASS the old make-mirror made the array on $dev"
	else
		echo "FAIL the old make-mirror could not make the array:"
		sed 's/^/    /' make-mirror.log
		return 0
	fi
	sim_unlock mirror || return 0
	as_root three-migrate.sh old
	echo "-- syncthing-three, as deployed on 2026-11-19, on /media/mirror/syncthing"
	if printf '%s\n' "$password" | ssh_as gavin@127.0.0.1 \
		"sudo -S -p '' docker compose -f /root/sim-old/compose.yaml up -d --quiet-pull" > old-up.log 2>&1; then
		echo "PASS the old syncthing-three is up"
	else
		echo "FAIL the old syncthing-three did not come up:"
		tail -n 10 old-up.log | sed 's/^/    /'
	fi
	as_root three-migrate.sh syncthing-up

	# The box's checkout on the commit under test, tracking itself so the blocks' own
	# `git pull --ff-only` finds nothing newer, as deploy_plans in run-host.sh does.
	sha=$(git -C "$repo" rev-parse HEAD)
	guest=$(ssh_as gavin@127.0.0.1 bash -s <<STEP 2>&1 || true
set -e
cd ~/infra
git fetch -q origin '$sha' 2>/dev/null || git fetch -q origin '${GITHUB_REF:-refs/heads/main}'
git checkout -q -B sim-under-test FETCH_HEAD
git config branch.sim-under-test.remote .
git config branch.sim-under-test.merge refs/heads/sim-under-test
git rev-parse HEAD
STEP
)
	if [ "$(printf '%s\n' "$guest" | tail -n 1)" != "$sha" ]; then
		echo "FAIL the box's checkout cannot be put on the commit under test, $sha:"
		printf '%s\n' "$guest" | sed 's/^/    /'
		return 0
	fi
	# The owner types gavin's password at each sudo; here a drop-in for the rename's length
	# stands in for that, and goes once it is done.
	as_root_sh 'printf "gavin ALL=(ALL) NOPASSWD: ALL\n" > /etc/sudoers.d/99-sim-rename && chmod 440 /etc/sudoers.d/99-sim-rename && visudo -cf /etc/sudoers.d/99-sim-rename' > /dev/null ||
		{ echo "FAIL could not let gavin's sudo run without a password for the rename"; return 0; }

	echo "===== the README's rename, block by block"
	run_block "rename 1"
	expect_in rename-1.log "the checkout has the rename" "rename 1 reads the checkout with the rename"
	run_block "rename 2"
	have=$(ssh_as gavin@127.0.0.1 'grep -c . rename-syncthing.txt' || true)
	[ "$have" = 3 ] && echo "PASS rename 2 recorded three lines: the UUID, the count and the certificate's hash" ||
		echo "FAIL rename 2 recorded ${have:-no} lines, not three"
	as_root three-migrate.sh record
	as_root three-migrate.sh stray-in
	run_block "rename 3" "rename 3 refused"
	expect_in rename-3-refused.log "rename 3: /media/mirror/incoming is not empty; nothing changed" "rename 3 refuses an incoming that holds a file"
	as_root three-migrate.sh refused
	as_root three-migrate.sh stray-out
	run_block "rename 3"
	as_root three-migrate.sh reshaped
	run_block "rename 3" "rename 3 again"
	expect_in rename-3-again.log "rename 3: /media/mirror/immich exists already; nothing changed" "rename 3 refuses to run twice"
	run_block "rename 4"
	as_root three-migrate.sh btrfs-label
	run_block "rename 5"
	expect_in rename-5.log locked "rename 5 prints locked"
	as_root three-migrate.sh locked
	run_block "rename 6"
	expect_in rename-6.log relabelled "rename 6 prints relabelled"
	as_root three-migrate.sh luks-label
	run_block "rename 7"
	as_root three-migrate.sh fstab
	run_block "rename 7" "rename 7 again"
	expect_in rename-7-again.log "rename 7: not exactly one /media/mirror line" "rename 7 refuses to run twice"
	# Run out of order, rename 9 and rename 11 must each refuse and change nothing.
	run_block "rename 9" "rename 9 early"
	expect_in rename-9-early.log "rename 9: crypttab does not name backup yet, so rename 8 has not finished; nothing changed" "rename 9 refuses to run before rename 8"
	run_block "rename 11" "rename 11 early"
	if grep -q 'transactional-update' rename-11-early.log; then
		echo "FAIL rename 11 ran transactional-update before renames 8 and 9"
	else
		echo "PASS rename 11 refuses to make a snapshot before renames 8 and 9"
	fi
	as_root_sh 'test -e /etc/systemd/system/mirror-scrub.timer && test -e /home/backup/.ssh/authorized_keys' &&
		echo "PASS and neither removed anything" || echo "FAIL a refused step removed files"
	run_block "rename 8"
	[ "$(grep -c 'post-install checks: ok' rename-8.log)" = 5 ] && echo "PASS rename 8 installed all five files" ||
		echo "FAIL rename 8 did not install all five files"
	run_block "rename 9"
	as_root three-migrate.sh units
	run_block "rename 10"
	as_root three-migrate.sh fan
	run_block "rename 11"
	as_root three-migrate.sh snapshot
	sim_reboot run_block "rename 12" || return 0
	run_block "rename 13"
	as_root three-migrate.sh booted
	# rename 14 is the phone's: the same command sim_unlock types, which the README's block
	# must hold word for word.
	want="ssh -t three 'sudo systemctl start systemd-cryptsetup@backup.service; and sudo systemctl start media-backup.mount'"
	readme_block "rename 14" | grep -qxF -- "$want" && echo "PASS rename 14's command is the one the simulation types" ||
		echo "FAIL rename 14's command differs from the one the simulation types"
	sim_unlock backup || return 0
	run_block "rename 15"
	expect_in rename-15.log "syncthing: the same subvolume, the same number of entries, the same certificate" "rename 15 finds Syncthing's subvolume as rename 2 recorded it"
	as_root three-migrate.sh unlocked
	# rename 16 is the phone's deploy play; its fallback on three, rename 16b, is the `up`
	# that stands in for it here. The play itself is checked against this box, in --check,
	# by run-host.sh's deploy stage.
	run_block "rename 16b"
	ssh_as gavin@127.0.0.1 "sudo docker inspect syncthing --format '{{range .Mounts}}{{.Source}} {{end}}'" > redeploy.log 2>&1
	expect_in redeploy.log "/media/backup/syncthing" "rename 16b recreated syncthing-three on /media/backup/syncthing"
	as_root three-migrate.sh redeployed
	run_block "rename 17"
	expect_in rename-17.log "/media/backup/syncthing healthy" "rename 17 reads Syncthing healthy on the new path"
	run_block "rename 18"
	as_root three-migrate.sh cleaned

	echo "===== the pull's setup, step 2, once zero's values are committed"
	# As the infra agent's commit would put them: the run's stand-ins in the checkout's
	# copies, put back afterwards so the deploy stage finds a clean checkout.
	for token in "${!standin[@]}"; do printf 's|%s|%s|g\n' "$token" "${standin[$token]}"; done > standin.sed
	ssh_as gavin@127.0.0.1 "cat > /tmp/standin.sed; cd ~/infra/hosts/three/leap/system; and sed -i -f /tmp/standin.sed restore-authorized-keys zero-known-hosts backup-ssh-config" < standin.sed
	run_block "pull setup 2"
	[ "$(grep -c 'post-install checks: ok' pull-setup-2.log)" = 10 ] && echo "PASS the pull's setup installed all ten files" ||
		echo "FAIL the pull's setup did not install all ten files"
	ssh_as gavin@127.0.0.1 "cd ~/infra; and git checkout -- hosts/three/leap/system/; and git status --short" | sed 's/^/    git status: /'
	as_root_sh 'rm /etc/sudoers.d/99-sim-rename' || echo "FAIL could not remove the rename's sudoers drop-in"

	echo "===== the renamed array, checked as a new one is"
	as_root three-unlocked.sh first
}

# ── server-unlock-arrays.yml, from the runner as the control node ────────────
# The play, run as the owner runs it, in a terminal, with play-prompts.py typing at its
# prompts. The play finds the volumes itself, from crypttab and fstab. Made here for the run:
# simextra, a btrfs RAID1 over two LUKS volumes on loop devices (simextra1, simextra2), with
# crypttab's default passphrase cache and one fstab line by UUID ordered after both units,
# as three's two-drive array will be. Its inventory adds two hosts to three: three-b, the
# same VM under another name, each kept to one mount by `only`, so the prompts are proved
# once per locked mount across hosts and not only once per play; and sim-gone, which
# nothing answers. Four runs: --check; the array's passphrase and a wrong one for simextra;
# Enter alone for simextra with the array already open; both passphrases after the README's
# lock command, where simextra2 must open from systemd's cache. simextra goes again
# afterwards, and the box is left as the README leaves it.
simextra_password=$(openssl rand -hex 12)
unlock_inv=$repo/ansible/inventory.sim-unlock
unlock_vars=$PWD/unlock-become.yml
unlock_become=(-e "@$unlock_vars")

# A play run: <label> <answers as JSON> [ansible-playbook argument]... Its transcript is
# unlock-<label>.log, its exit status unlock_rc, and the volumes it asked for, in order and
# comma-separated, unlock_prompts. gavin's sudo password goes in as -K's would, unless
# unlock_become is set to something else (empty: as if -K were left off).
unlock_run() {
	local label=$1 answers=$2 s
	shift 2
	unlock_rc=0
	( cd "$repo/ansible" && SIM_ANSWERS=$answers ANSIBLE_CONFIG=$repo/ansible/ansible.cfg \
		python3 -I "$here/host/play-prompts.py" ansible-playbook -i "$unlock_inv" \
		playbooks/server-unlock-arrays.yml "${unlock_become[@]}" "$@" ) > "unlock-$label.log" 2>&1 || unlock_rc=$?
	for s in "$password" "$luks_password" "$simextra_password"; do
		if grep -qF "$s" "unlock-$label.log"; then
			echo "FAIL a secret appeared in the unlock play's output ($label)"
			sed -i "s/$s/<secret>/g" "unlock-$label.log"
		fi
	done
	grep -vE '^prompted: ' "unlock-$label.log" | grep -E '^ +(three|three-b|sim-gone)( \S+)?: |Error|FAIL' | sed 's/^/    | /'
	unlock_prompts=$(sed -n 's/^prompted: //p' "unlock-$label.log" | paste -sd, -)
	echo "    exit $unlock_rc; asked for: ${unlock_prompts:-nothing}"
	# The mount starts Docker, which can turn a new ssh connection away for a moment.
	wait_gavin static
}
# A line of the play's summary: <label> <line> <what it proves>.
unlock_says() {
	if grep -qE "^ +$2" "unlock-$1.log"; then echo "PASS $3"; else echo "FAIL $3: no '$2' in its summary"; fi
}
unlock_asked() { # <label> <mounts, comma-separated> <what it proves>
	if [ "$unlock_prompts" = "$2" ]; then echo "PASS $3"; else echo "FAIL $3: it asked for '${unlock_prompts:-nothing}'"; fi
}
# Runs a check on the box as root: <what it proves> <shell>.
box_check() {
	if { printf '%s\n' "$password"; printf '%s\n' "$2"; } | ssh_as gavin@127.0.0.1 "sudo -S -p '' bash -s" > box-check.log 2>&1; then
		echo "PASS $1"
	else
		echo "FAIL $1:"
		tail -n 8 box-check.log | sed 's/^/    /'
	fi
}
# A volume locked as the play must leave one it did not unlock: closed, its unit neither
# active nor failed, and no passphrase request left waiting.
locked_check() { # <name> <what it proves>
	box_check "$2" "
		test ! -e /dev/mapper/$1 || { echo /dev/mapper/$1 exists; exit 1; }
		s=\$(systemctl show -p ActiveState --value systemd-cryptsetup@$1.service); echo \"unit: \$s\"
		[ \"\$s\" = inactive ] || exit 1
		! ls /run/systemd/ask-password/ask.* 2> /dev/null"
}
# Open and mounted as after the README's unlock: the LUKS unit active, the mount from its
# device, nosuid and nodev.
open_check() { # <name> <mount> <what it proves>
	box_check "$3" "
		systemctl is-active systemd-cryptsetup@$1.service || exit 1
		o=\$(findmnt -no SOURCE,OPTIONS $2); echo \"\$o\"
		echo \"\$o\" | grep -qE '^/dev/mapper/$1(\\[| )' && echo \"\$o\" | grep -qw nosuid && echo \"\$o\" | grep -qw nodev"
}

sim_unlock_play() {
	local -
	local lock right wrong
	set +e
	echo "===== server-unlock-arrays.yml, in a terminal, from the runner"
	if ! command -v ansible-playbook > /dev/null; then
		fail_or_skip "no ansible-playbook here"
		return 0
	fi
	# simextra: LUKS2 on two loop devices, with one passphrase as the key file's whole
	# content, which is what a typed passphrase is; a btrfs RAID1 across both; crypttab lines
	# with the default cache and an fstab line by UUID, ordered after both units, noauto.
	# /var/simextra, since the root is read-only.
	if ! { printf '%s\n' "$password"; cat <<SETUP; } | ssh_as gavin@127.0.0.1 "sudo -S -p '' bash -s" > simextra.log 2>&1; then
set -e
cp -a /etc/crypttab /root/crypttab.sim; cp -a /etc/fstab /root/fstab.sim
for n in 1 2; do
	truncate -s 200M /var/tmp/simextra\$n.img
	dev=\$(losetup -f --show /var/tmp/simextra\$n.img)
	printf '%s' '$simextra_password' | cryptsetup luksFormat -q --type luks2 --pbkdf pbkdf2 --pbkdf-force-iterations 1000 --key-file=- "\$dev"
	printf '%s' '$simextra_password' | cryptsetup open --key-file=- "\$dev" simextra\$n
	printf 'simextra%s %s none luks,noauto\n' "\$n" "\$dev" >> /etc/crypttab
	echo "simextra\$n is on \$dev"
done
mkfs.btrfs -q -d raid1 -m raid1 /dev/mapper/simextra1 /dev/mapper/simextra2
uuid=\$(blkid -s UUID -o value /dev/mapper/simextra1)
cryptsetup close simextra1; cryptsetup close simextra2
printf 'UUID=%s /var/simextra btrfs noauto,nofail,x-systemd.after=systemd-cryptsetup@simextra1.service,x-systemd.after=systemd-cryptsetup@simextra2.service,nosuid,nodev 0 0\n' "\$uuid" >> /etc/fstab
mkdir -p /var/simextra
systemctl daemon-reload
SETUP
		echo "FAIL could not make simextra:"
		sed 's/^/    /' simextra.log
		return 0
	fi
	sed 's/^/    /' simextra.log
	cat > "$unlock_inv" <<INV
[fleet]
three ansible_host=127.0.0.1 ansible_port=$static_port ansible_user=gavin ansible_ssh_private_key_file=$PWD/key ansible_ssh_common_args='-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null' only='^/media/backup\$'
three-b ansible_host=127.0.0.1 ansible_port=$static_port ansible_user=gavin ansible_ssh_private_key_file=$PWD/key ansible_ssh_common_args='-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null' only='^/var/simextra\$'
sim-gone ansible_host=127.0.0.1 ansible_port=9 ansible_user=gavin
[control]
localhost
INV
	( umask 077; printf 'ansible_become_password: "%s"\n' "$password" > "$unlock_vars" )
	install -d -m 700 "$HOME/.ssh/cp"
	right=$(printf '{"/media/backup on three": "%s", "/var/simextra on three-b": "%s"}' "$luks_password" "$simextra_password")
	wrong=$(printf '{"/media/backup on three": "%s", "/var/simextra on three-b": "not-%s"}' "$luks_password" "$simextra_password")

	echo "-- --check: reads, asks nothing, changes nothing"
	unlock_run check '{}' -l three,three-b --check
	[ "$unlock_rc" = 0 ] && echo "PASS --check exits 0" || echo "FAIL --check exited $unlock_rc"
	unlock_asked check "" "--check asks for nothing"
	unlock_says check "three /media/backup: DRY RUN: locked" "--check finds the array and reads it as locked"
	unlock_says check "three-b /var/simextra: DRY RUN: locked" "--check finds simextra's two volumes under one mount"
	locked_check backup "--check leaves the array locked"

	echo "-- no -K: sudo is checked, and refused readably, before any prompt"
	unlock_become=()
	unlock_run nosudo "$right" -l three
	unlock_become=(-e "@$unlock_vars")
	unlock_asked nosudo "" "with no sudo password the play asks for no passphrase"
	if [ "$unlock_rc" != 0 ] && grep -qE 'Check sudo answers on three .*FAILED' unlock-nosudo.log &&
		grep -qiE 'sudo password|password is required' unlock-nosudo.log; then
		echo "PASS with no sudo password the play stops at its sudo check, saying why"
	else
		echo "FAIL with no sudo password the play did not stop at its sudo check with the reason (exit $unlock_rc):"
		grep -E 'sudo|Error|FAILED' unlock-nosudo.log | tail -n 6 | sed 's/^/    /'
	fi
	grep -q 'output has been hidden' unlock-nosudo.log &&
		echo "FAIL the only word on the sudo failure is that output was hidden" ||
		echo "PASS the sudo failure is not hidden by no_log"
	locked_check backup "with no sudo password the array stays locked"

	echo "-- the array's passphrase, and a wrong one for simextra; sim-gone unreachable"
	unlock_run first "$wrong"
	unlock_asked first "/media/backup on three,/var/simextra on three-b" "the play asks once for each locked mount, across both hosts, naming each"
	unlock_says first "three /media/backup: unlocked, and mounted" "the array is unlocked"
	open_check backup /media/backup "the array is mounted from /dev/mapper/backup, nosuid and nodev, and systemd-cryptsetup@backup.service is active"
	unlock_says first "three-b /var/simextra: failed: simextra1: wrong passphrase; still locked; simextra2: wrong passphrase; still locked; not mounted" "a wrong passphrase is reported for each volume, and nothing mounted"
	locked_check simextra1 "a wrong passphrase leaves simextra1 locked, its unit not failed, nothing waiting"
	locked_check simextra2 "a wrong passphrase leaves simextra2 locked, its unit not failed, nothing waiting"
	unlock_says first "sim-gone: unreachable" "a host nothing answers is reported unreachable"
	[ "$unlock_rc" != 0 ] && echo "PASS the play ends failed after a wrong passphrase, having done the rest" ||
		echo "FAIL the play exited 0 after a wrong passphrase"

	echo "-- the array already open; Enter alone for simextra"
	unlock_run decline '{"/var/simextra on three-b": ""}' -l three,three-b
	unlock_asked decline "/var/simextra on three-b" "an open array is not asked for; the locked mount is"
	unlock_says decline "three /media/backup: already open" "the open array is reported already open"
	unlock_says decline "three-b /var/simextra: left locked: no passphrase given" "Enter alone is reported as left locked, no passphrase given"
	locked_check simextra1 "Enter alone leaves simextra1 locked and its unit never started"
	locked_check simextra2 "Enter alone leaves simextra2 locked and its unit never started"
	[ "$unlock_rc" = 0 ] && echo "PASS a declined volume is not a failure" || echo "FAIL the play exited $unlock_rc with one volume declined"

	echo "-- the README's lock command, then both passphrases"
	lock=$(awk '/^# lock three.s array/ { want = 1 } want && /^ssh -t three / { print; exit }' "$repo/hosts/three/leap/README.md" |
		sed "s/^ssh -t three '//; s/'\$//")
	echo "    the README's lock: $lock"
	if [ -n "$lock" ] && SIM_SUDO_PW=$password python3 -I "$here/host/unlock.py" \
		-i key -p "$(cat port)" -o StrictHostKeyChecking=no -o UserKnownHostsFile=known \
		-o BatchMode=yes gavin@127.0.0.1 -- "$lock" > lock.log 2>&1 && grep -q '^locked' lock.log; then
		echo "PASS the README's lock command locks the array the play unlocked"
	else
		echo "FAIL the README's lock command did not print locked:"
		tail -n 8 lock.log | sed 's/^/    /'
	fi
	locked_check backup "the array is closed after the lock"
	box_check "Docker stopped with the mount" '! systemctl is-active --quiet docker'
	unlock_run again "$right" -l three,three-b
	unlock_asked again "/media/backup on three,/var/simextra on three-b" "the play asks once for each locked mount"
	unlock_says again "three /media/backup: unlocked" "the array is unlocked again"
	unlock_says again "three-b /var/simextra: unlocked, and mounted, systemd's cached passphrase opening simextra2" "simextra's two volumes open on one typing, the second from systemd's cache, then the mount"
	open_check backup /media/backup "the array is open and mounted, nosuid and nodev, its unit active"
	box_check "simextra is mounted from one of its volumes, nosuid and nodev, both units active" "
		systemctl is-active systemd-cryptsetup@simextra1.service systemd-cryptsetup@simextra2.service || exit 1
		o=\$(findmnt -no SOURCE,OPTIONS /var/simextra); echo \"\$o\"
		echo \"\$o\" | grep -qE '^/dev/mapper/simextra[12](\\[| )' && echo \"\$o\" | grep -qw nosuid && echo \"\$o\" | grep -qw nodev"
	[ "$unlock_rc" = 0 ] && echo "PASS the play exits 0 when every volume unlocks" || echo "FAIL the play exited $unlock_rc"
	# The patterns from a file, not grep's arguments, which would put them in a process list.
	box_check "neither passphrase is in the box's journal" "
		p=\$(mktemp); printf '%s\n' '$luks_password' '$simextra_password' > \"\$p\"
		journalctl -b --no-pager | grep -qFf \"\$p\"; r=\$?; rm -f \"\$p\"; [ \"\$r\" = 1 ]"

	# simextra goes, and crypttab and fstab are put back as the README leaves them.
	box_check "simextra is removed and crypttab and fstab put back" '
		systemctl stop var-simextra.mount systemd-cryptsetup@simextra1.service systemd-cryptsetup@simextra2.service
		cp -a /root/crypttab.sim /etc/crypttab && cp -a /root/fstab.sim /etc/fstab && rm /root/crypttab.sim /root/fstab.sim
		for n in 1 2; do losetup -j /var/tmp/simextra$n.img -O NAME --noheadings | xargs -r losetup -d; rm -f /var/tmp/simextra$n.img; done
		rmdir /var/simextra; systemctl daemon-reload
		! grep -q simextra /etc/crypttab /etc/fstab'
	rm -f "$unlock_inv" "$unlock_vars"
}

sim_after_reboot() {
	# Only after a reboot: the first boot may still run the initramfs's own connection.
	# shellcheck disable=SC2016  # the box's shell expands it
	box_check "after a reboot the Ethernet runs on wired-dhcp" \
		'a=$(nmcli -t -f NAME,TYPE connection show --active); echo "$a"; echo "$a" | grep -qx "wired-dhcp:802-3-ethernet"'
	echo "===== the array after the reboot, unlocked again"
	# The fresh box is unlocked by the play, the migrated one by the README's command, which
	# the fresh box already ran after its first boot.
	if [ "$variant" = fresh ]; then
		sim_unlock_play
	else
		sim_unlock || return 0
	fi
	as_root three-unlocked.sh again
}
