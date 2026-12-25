# shellcheck shell=bash
# shellcheck disable=SC2034,SC2054  # read by run-host.sh; commas belong to qemu
# three's stand-ins for sim/microos/run-host.sh; sourced, never run.
#
# three's tunnel config has been tracked since the visit, so run-host.sh gives it a moved
# box's stick, with tunnel credentials and syncthing-three's .env. After the first boot
# and the setup play, the hooks below do what the visit did next: put a tunnel in place as
# server-create-host-tunnel.yml and install-system-file would, format the drive with
# make-backup, and unlock it with the README's own command.

# zero's three values in three's files, swapped for the run's own stand-ins:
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
	-device usb-storage,bus=xhci.0,drive=backup,serial=WD-WXB2D76N8PYJ
)

luks_password=$(openssl rand -hex 12)

# The unlock, exactly as hosts/three/leap/README.md gives it, typed at a
# terminal: unlock.py answers sudo's prompt and then systemd's.
sim_unlock() {
	if SIM_SUDO_PW=$password SIM_LUKS_PW=$luks_password python3 -I "$here/host/unlock.py" \
		-i key -p "$(cat port)" -o StrictHostKeyChecking=no -o UserKnownHostsFile=known \
		-o BatchMode=yes gavin@127.0.0.1 \
		-- "sudo systemctl start systemd-cryptsetup@WXB2D76N8PYJ.service; and sudo systemctl start media-backup.mount" \
		> unlock.log 2>&1; then
		echo "PASS the README's command unlocks and mounts the array"
	else
		echo "FAIL the README's command did not unlock the array:"
		tail -n 15 unlock.log | sed 's/^/    /'
		return 1
	fi
	wait_after_backup_mount
}

wait_after_backup_mount() {
	# SSH can answer before the mount's Docker start job changes the firewall. Probe
	# Docker over a new SSH connection so both have to be ready before the checks run.
	local attempt
	for ((attempt = 1; attempt <= 30; attempt++)); do
		if ssh_as gavin@127.0.0.1 'systemctl is-active --quiet docker.service' < /dev/null; then
			echo "SSH and Docker ready after mounting the backup array (probe $attempt)"
			return 0
		fi
		sleep 2
	done
	echo "FAIL SSH or Docker did not become ready after mounting the backup array; the console says:"
	python3 -I "$here/serial-login.py" serial.sock "$root_password" "$(cat <<'DIAG'
firewall-cmd --state; firewall-cmd --get-active-zones; firewall-cmd --list-all
nft list ruleset | head -n 120
journalctl -b --no-pager -u docker -u firewalld | tail -n 60
ss -tlnp | head -n 20; systemctl --no-pager status sshd | head -n 12
DIAG
)" || tail -n 60 serial.log
	return 1
}

sim_after_setup() {
	local dev
	echo "===== three's tunnel, as server-create-host-tunnel.yml and install-system-file leave it"
	# Stand-in credentials, and a config in the shape of every host's, then the start
	# cloudflared gets once the config is in place.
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
	elif grep -q 'not new\|WXB2D76N8PYJ exists' make-backup-again.log; then
		echo "PASS make-backup refuses a drive that is not new"
	else
		echo "FAIL make-backup refused for another reason: $(tail -n 1 make-backup-again.log)"
	fi
	# A FAIL is already printed; returning keeps the run from dying silently under set -e.
	sim_unlock || return 0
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
# afterwards, and the box is left as the tracked files leave it.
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
	grep -E "^ +- '(three|three-b|sim-gone)( \S+)?: |Error|FAIL" "unlock-$label.log" | sed 's/^/    | /'
	unlock_prompts=$(sed -n 's/^prompted: //p' "unlock-$label.log" | paste -sd, -)
	echo "    exit $unlock_rc; asked for: ${unlock_prompts:-nothing}"
	case "$label" in
	first|again) wait_after_backup_mount ;;
	*) wait_gavin static ;;
	esac
}
# A line of the play's summary: <label> <line> <what it proves>.
unlock_says() {
	if unlock_summary "unlock-$1.log" | grep -E "^$2" >/dev/null; then echo "PASS $3"; else echo "FAIL $3: no '$2' in its summary"; fi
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
	locked_check WXB2D76N8PYJ "--check leaves the array locked"

	echo "-- no -K: sudo is checked, and refused readably, before any prompt"
	unlock_become=()
	unlock_run nosudo "$right" -l three
	unlock_become=(-e "@$unlock_vars")
	unlock_asked nosudo "" "with no sudo password the play asks for no passphrase"
	if [ "$unlock_rc" != 0 ] && sed -n '/^TASK \[Check sudo answers on three\]/,/^TASK /p' unlock-nosudo.log |
		grep -qE '^fatal: \[three\]: FAILED!' &&
		grep -qiE 'sudo password|password is required' unlock-nosudo.log; then
		echo "PASS with no sudo password the play stops at its sudo check, saying why"
	else
		echo "FAIL with no sudo password the play did not stop at its sudo check with the reason (exit $unlock_rc):"
		grep -E 'sudo|Error|FAILED' unlock-nosudo.log | tail -n 6 | sed 's/^/    /'
	fi
	grep -q 'output has been hidden' unlock-nosudo.log &&
		echo "FAIL the only word on the sudo failure is that output was hidden" ||
		echo "PASS the sudo failure is not hidden by no_log"
	locked_check WXB2D76N8PYJ "with no sudo password the array stays locked"

	echo "-- the array's passphrase, and a wrong one for simextra; sim-gone unreachable"
	unlock_run first "$wrong"
	unlock_asked first "/media/backup on three,/var/simextra on three-b" "the play asks once for each locked mount, across both hosts, naming each"
	unlock_says first "three /media/backup: unlocked, and mounted" "the array is unlocked"
	open_check WXB2D76N8PYJ /media/backup "the array is mounted from /dev/mapper/WXB2D76N8PYJ, nosuid and nodev, and systemd-cryptsetup@WXB2D76N8PYJ.service is active"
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
	locked_check WXB2D76N8PYJ "the array is closed after the lock"
	box_check "Docker stopped with the mount" '! systemctl is-active --quiet docker'
	unlock_run again "$right" -l three,three-b
	unlock_asked again "/media/backup on three,/var/simextra on three-b" "the play asks once for each locked mount"
	unlock_says again "three /media/backup: unlocked" "the array is unlocked again"
	unlock_says again "three-b /var/simextra: unlocked, and mounted, systemd's cached passphrase opening simextra2" "simextra's two volumes open on one typing, the second from systemd's cache, then the mount"
	open_check WXB2D76N8PYJ /media/backup "the array is open and mounted, nosuid and nodev, its unit active"
	box_check "simextra is mounted from one of its volumes, nosuid and nodev, both units active" "
		systemctl is-active systemd-cryptsetup@simextra1.service systemd-cryptsetup@simextra2.service || exit 1
		o=\$(findmnt -no SOURCE,OPTIONS /var/simextra); echo \"\$o\"
		echo \"\$o\" | grep -qE '^/dev/mapper/simextra[12](\\[| )' && echo \"\$o\" | grep -qw nosuid && echo \"\$o\" | grep -qw nodev"
	[ "$unlock_rc" = 0 ] && echo "PASS the play exits 0 when every volume unlocks" || echo "FAIL the play exited $unlock_rc"
	# The patterns from a file, not grep's arguments, which would put them in a process list.
	box_check "neither passphrase is in the box's journal" "
		p=\$(mktemp); printf '%s\n' '$luks_password' '$simextra_password' > \"\$p\"
		journalctl -b --no-pager | grep -qFf \"\$p\"; r=\$?; rm -f \"\$p\"; [ \"\$r\" = 1 ]"

	# simextra goes, and crypttab and fstab are put back as the tracked files leave them.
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
	sim_unlock_play
	as_root three-unlocked.sh again
}
