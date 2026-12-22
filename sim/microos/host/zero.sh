# shellcheck shell=bash
# shellcheck disable=SC2034,SC2054,SC2154  # read by run-host.sh; commas belong to qemu; $c, $here, $password and the helpers are run-host.sh's
# zero's stand-ins for sim/microos/run-host.sh; sourced, never run.
#
# Its stick is a moved box's, with zero's own carry-over besides: the Tailscale state,
# root's restore key with three's host key, Immich's .env and pearl-wallet's volume, and no
# secrets directory, which make-stick refuses on zero. Its disks are built in a VM of their
# own first (make_disks). Its array is LOCKED at every boot, as crypttab leaves it, and the
# hooks below open it with server-unlock-arrays.yml, from the runner, before each run of the
# box's checks; the first time, with a container waiting on the bare mountpoint, which must
# come back by itself. After the play they pull zero's snapshots as three would.

# What the run makes up for zero's values: the run's key for three's pull, in the one key
# line backup-authorized-keys holds, and qemu's host address for three's tailnet address in
# its from=, since the runner's connections into the VM arrive from it (as in host/three.sh,
# where the same address stands in for zero's); a key for root's restore and one for
# three's host key in its known_hosts; the array's passphrase, which the disks are formatted
# with and the unlock play is given; and the Docker store's subvolume id, which make_disks
# gives the new store.
rm -f pull-key pull-key.pub restore-key restore-key.pub three-host three-host.pub luks-pass
ssh-keygen -q -t ed25519 -N '' -C 'sim three backup-pull' -f pull-key
ssh-keygen -q -t ed25519 -N '' -C 'sim zero restore' -f restore-key
ssh-keygen -q -t ed25519 -N '' -C 'sim three host' -f three-host
# luks-pass is the passphrase as a file, which is all cryptsetup's --key-file needs while
# the disks are built; the booted box only gets it typed at the unlock play.
luks_password=$(openssl rand -hex 12)
printf '%s' "$luks_password" > luks-pass
store_id=257
pull_line=$(grep '^restrict,' "$repo/hosts/zero/leap/system/backup-authorized-keys")
three_pull_key=${pull_line##*\" }
three_addr=$(printf '%s\n' "$pull_line" | sed -n 's/.*from="\([^"]*\)".*/\1/p')
if [ -z "$three_pull_key" ] || [ -z "$three_addr" ]; then
	echo "FAIL could not read three's key and address out of zero's backup-authorized-keys"
	exit 1
fi
declare -A standin=(
	["$three_pull_key"]="$(cat pull-key.pub)"
	["$three_addr"]=192.168.86.1
)

# qemu's user network on zero's subnet, so its static address answers.
sim_net=192.168.86.0/24
sim_gateway=192.168.86.1
sim_dns=192.168.86.3
sim_address=192.168.86.100
sim_dhcp_address=192.168.86.15

tunnel_id=ce28c17c-a722-4ba1-8e46-21985337f13f

# Immich and Syncthing require no name from .env; anything asked for gets a made-up value.
standin_env() { openssl rand -hex 16; }
# The deploy stage plans these. pearl-wallet is left out: its image is built on the box,
# and its preflight hook refuses a volume with no wallet, which only the owner makes.
deployments=(immich syncthing)
carried=()
volumes=(pearl-wallet_wallet)

# The carry-over as make-stick writes it on zero, in place of run-host.sh's per-deployment
# one: Immich's .env alone, with the paths its .env.example names, and no secrets directory;
# then zero's own items.
sim_carry() {
	rm -rf "${c:?}/env" "${c:?}/home"
	mkdir -p "$c/env" "$c/tailscale" "$c/root-ssh"
	printf '%s\n' UPLOAD_LOCATION=/media/immich/data DB_DATA_LOCATION=/media/immich/db \
		TZ=Etc/UTC "DB_PASSWORD=$(openssl rand -hex 16)" DB_USERNAME=postgres \
		DB_DATABASE_NAME=immich SIM_STANDIN=1 > "$c/env/immich.env"
	# A state tailscaled can start from, with a key of the run's that it keeps when it
	# writes the file back, so the checks can tell the carried file from a new one.
	printf '{"_sim-marker":"c2lt"}\n' > "$c/tailscale/tailscaled.state"
	cp restore-key "$c/root-ssh/restore"
	cp restore-key.pub "$c/root-ssh/restore.pub"
	printf '%s %s\n' "$three_addr" "$(cut -d' ' -f1,2 three-host.pub)" > "$c/root-ssh/known_hosts"
	echo "zero's carry-over: Immich's .env, the Tailscale state, the restore key"
}

# ── zero's disks, built in a VM of their own ─────────────────────────────────
# The SSD and the two hard disks, on USB as zero's are, told apart by their serials. They
# are built inside a first, throwaway guest from the same image (host/zero-disks/), so
# make-bcache and cryptsetup never run on the runner. Its own work directory, so its key,
# config drive and qemu files leave the run's alone.
disk_spec() {
	local d
	for d in "$@"; do
		printf '%s\n' -drive "if=none,id=$d,file=$PWD/$d.qcow2,format=qcow2" \
			-device "usb-storage,bus=xhci.0,drive=$d,id=u$d,serial=SIM${d^^}"
	done
}
mapfile -t disk_args < <(disk_spec ssd back0 back1)
make_disks() {
	local base=$PWD/base.qcow2
	qemu-img create -q -f qcow2 ssd.qcow2 28G
	qemu-img create -q -f qcow2 back0.qcow2 4G
	qemu-img create -q -f qcow2 back1.qcow2 4G
	# A subshell for the directory; each step chained, since set -e does not reach inside
	# a command whose status is tested.
	(
		rm -rf disks && mkdir disks && cd disks &&
			qemu-img create -q -f qcow2 -F qcow2 -b "$base" disk.qcow2 40G &&
			make_config_drive "$here/host/zero-disks" &&
			boot_vm "${disk_args[@]}" &&
			wait_for_ssh &&
			ssh_vm 'cat > /root/luks-pass' < ../luks-pass &&
			ssh_vm "STORE_ID=$store_id bash -s" < "$here/host/zero-disks/build.sh" 2>&1 &&
			{ ssh_vm 'systemctl poweroff' || true; } &&
			wait_for_poweroff
	) || { echo "FAIL zero's disks could not be built"; return 1; }
}

# The setup play's reboots leave the array closed again, so it is opened before the pull.
sim_after_setup() {
	echo "===== the array after the setup play's reboots, closed again, opened by the play"
	zero_play after-setup
	[ "$unlock_rc" = 0 ] && [ "$unlock_prompts" = "/media/immich on zero" ] &&
		echo "PASS the play opens the array again after the reboots, asking once" ||
		echo "FAIL the play did not open the array after the reboots (exit $unlock_rc, asked for '${unlock_prompts:-nothing}')"
	sim_pull
}

# ── three's pull, from the runner standing in for three ──────────────────────
# The run's pull key, in the line the play installed for three's, with the runner's
# address in its from=. The listing of the snapshots module must name the newest timeline
# snapshot, which checks-zero.sh had snapper-immich.service take with --no-dbus, so the
# forced command, sudo's rule and setpriv are all proved at once.
sim_pull() {
	local newest out rsh key
	# The setup play installs the tracked key, which is three's real one; the runner holds
	# only its stand-in. Put the stand-in in that one line, with the runner's address in its
	# from=, so what this proves is the forced command and the sudo rule, not the key's text.
	key=$(cut -d' ' -f1,2 pull-key.pub)
	if ! root_sh "sed -i -e 's|$three_pull_key|$key|' -e 's|$three_addr|192.168.86.1|' /home/backup/.ssh/authorized_keys && grep -qF '$key' /home/backup/.ssh/authorized_keys"; then
		echo "FAIL could not put the run's pull key into zero's authorized_keys"
		return
	fi
	rsh="ssh -i $PWD/pull-key -p $(cat port) -o StrictHostKeyChecking=no"
	rsh+=" -o UserKnownHostsFile=/dev/null -o BatchMode=yes"
	echo "===== three's pull of zero's snapshots, from the runner"
	newest=$(root_sh "snapper --no-dbus --csvout -c immich list --columns number,description" |
		awk -F, '$2 == "timeline" { n = $1 } END { print n }')
	echo "    the newest timeline snapshot of immich: ${newest:-none}"
	if timeout 120 rsync -e "$rsh" backup@127.0.0.1::snapshots/ > pull-list.txt 2>&1 &&
		[ -n "$newest" ] && awk '{ print $NF }' pull-list.txt | grep -qx "$newest"; then
		echo "PASS three's key lists zero's snapshots through the forced rsync daemon, $newest included"
	else
		echo "FAIL three's key could not list zero's snapshots:"
		sed 's/^/    /' pull-list.txt
	fi
	sed 's/^/    | /' pull-list.txt
	# Any command asked for gets the daemon's greeting, never a shell's answer.
	# shellcheck disable=SC2086  # $rsh is the command line rsync is given, split as rsync splits it
	out=$(timeout 30 $rsh backup@127.0.0.1 id < /dev/null 2>&1 || true)
	case "$out" in
	*uid=*) echo "FAIL three's key ran a command on zero: $out" ;;
	*@RSYNCD*) echo "PASS three's key gets the rsync daemon whatever it asks for" ;;
	*) echo "FAIL three's key got neither the daemon nor a shell: $out" ;;
	esac
}

# ── the array, locked at boot and opened by the play ─────────────────────────
# Run by run-host.sh before every run of the box's checks, which need the array open and
# mounted: crypttab leaves both members closed at each boot, so the play is what opens them.
# The first time (a marker file keeps the count across run-host.sh's subshells) the box is
# looked at as the boot left it, and a stand-in container under restart: always that reads a
# marker on the array is started on the bare mountpoint, as Immich's would be; the play must
# then bring the container back by itself once the array mounts (docs/decisions.md § A late
# or missing array), with nobody at the box.
unlock_inv=$repo/ansible/inventory.sim-unlock
unlock_vars=$PWD/unlock-become.yml

# One run of the play: <label> [ansible-playbook argument]... Its transcript is
# unlock-<label>.log and its exit status unlock_rc. gavin's sudo password goes in as -K's
# would, and the passphrase at the prompt, as play-prompts.py types it.
zero_play() {
	local label=$1 s
	shift
	unlock_rc=0
	cat > "$unlock_inv" <<INV
[fleet]
zero ansible_host=127.0.0.1 ansible_port=$static_port ansible_user=gavin ansible_ssh_private_key_file=$PWD/key ansible_ssh_common_args='-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null'
[control]
localhost
INV
	( umask 077; printf 'ansible_become_password: "%s"\n' "$password" > "$unlock_vars" )
	install -d -m 700 "$HOME/.ssh/cp"
	( cd "$repo/ansible" && SIM_ANSWERS=$(printf '{"/media/immich on zero": "%s"}' "$luks_password") \
		ANSIBLE_CONFIG=$repo/ansible/ansible.cfg python3 -I "$here/host/play-prompts.py" \
		ansible-playbook -i "$unlock_inv" playbooks/server-unlock-arrays.yml -e "@$unlock_vars" "$@" \
		) > "unlock-$label.log" 2>&1 || unlock_rc=$?
	for s in "$password" "$luks_password"; do
		if grep -qF "$s" "unlock-$label.log"; then
			echo "FAIL a secret appeared in the unlock play's output ($label)"
			sed -i "s/$s/<secret>/g" "unlock-$label.log"
		fi
	done
	grep -vE '^prompted: ' "unlock-$label.log" | grep -E '^ +zero( \S+)?: |Error|FAIL' | sed 's/^/    | /'
	unlock_prompts=$(sed -n 's/^prompted: //p' "unlock-$label.log" | paste -sd, -)
	echo "    exit $unlock_rc; asked for: ${unlock_prompts:-nothing}"
	rm -f "$unlock_inv" "$unlock_vars"
	# The mount can turn a new ssh connection away for a moment, as on three.
	wait_gavin static
}

# A line of the play's summary: <label> <line> <what it proves>.
zero_says() {
	if grep -qE "^ +$2" "unlock-$1.log"; then echo "PASS $3"; else echo "FAIL $3: no '$2' in its summary"; fi
}

sim_before_checks() {
	local i n ok
	if [ -e locked-boot-seen ]; then
		echo "===== the array after the reboot, locked as every boot leaves it, then opened by the play"
		zero_play after-reboot
		[ "$unlock_rc" = 0 ] && [ "$unlock_prompts" = "/media/immich on zero" ] &&
			echo "PASS the play opens the array after a reboot, asking once" ||
			echo "FAIL the play did not open the array after a reboot (exit $unlock_rc, asked for '${unlock_prompts:-nothing}')"
		return 0
	fi
	: > locked-boot-seen
	echo "===== the array as the boot left it: closed, nothing waiting"
	root_sh 'test ! -e /dev/mapper/data-4 && test ! -e /dev/mapper/WX12D96442JJ && ! mountpoint -q /media/immich && ! mountpoint -q /media/syncthing' &&
		echo "PASS neither member is open and neither /media mount is mounted" ||
		echo "FAIL a member is open or a /media mount is mounted at boot"
	# shellcheck disable=SC2016  # the box's shell expands it
	root_sh 'for u in "systemd-cryptsetup@data\x2d4.service" systemd-cryptsetup@WX12D96442JJ.service; do [ "$(systemctl show -p ActiveState --value "$u")" = inactive ] || exit 1; done; ! ls /run/systemd/ask-password/ask.* 2> /dev/null' &&
		echo "PASS both LUKS units are inactive and no passphrase request waits" ||
		echo "FAIL a LUKS unit was started at boot, or a request waits for a passphrase"
	root_sh 'systemctl is-active docker' > /dev/null &&
		echo "PASS Docker runs on its own store with the array closed" ||
		echo "FAIL Docker does not run with the array closed"
	root_sh "docker run -d --restart always --name sim-late -v /media/immich:/data:ro \
		docker.io/library/alpine:3.22 sh -c 'cat /data/marker && exec sleep infinity'" > /dev/null ||
		echo "FAIL could not start the stand-in container on the bare mountpoint"
	for i in $(seq 1 20); do
		n=$(root_sh "docker inspect -f '{{.RestartCount}}' sim-late" || true)
		[ "${n:-0}" -gt 0 ] 2>/dev/null && break
		sleep 3
	done
	root_sh 'docker logs sim-late 2>&1 | tail -n 1' | grep -q 'No such file' &&
		echo "PASS the container fails on the bare mountpoint, and Docker keeps restarting it" ||
		echo "FAIL the container is not failing on the bare mountpoint: $(root_sh 'docker logs sim-late 2>&1 | tail -n 1')"
	n=$(root_sh 'docker logs sim-late 2>&1 | grep -cx marker' || true)

	echo "===== server-unlock-arrays.yml for zero, from the runner"
	zero_play check --check
	[ "$unlock_rc" = 0 ] && [ -z "$unlock_prompts" ] &&
		echo "PASS --check exits 0 and asks for nothing" ||
		echo "FAIL --check exited $unlock_rc, asked for '${unlock_prompts:-nothing}'"
	zero_says check "zero /media/immich: DRY RUN: locked" "--check finds the array's one mount and reads it as locked"
	root_sh 'test ! -e /dev/mapper/data-4 && test ! -e /dev/mapper/WX12D96442JJ' &&
		echo "PASS --check leaves both members closed" || echo "FAIL --check opened a member"
	zero_play first
	[ "$unlock_rc" = 0 ] && [ "$unlock_prompts" = "/media/immich on zero" ] &&
		echo "PASS the play exits 0, asking once for the array's two members" ||
		echo "FAIL the play exited $unlock_rc, asked for '${unlock_prompts:-nothing}'"
	zero_says first "zero /media/immich: unlocked, and mounted" "the play opens both members and mounts the array"
	zero_says first ".*volumes data-4, WX12D96442JJ" "the summary names both volumes of the one mount"
	root_sh 'mountpoint -q /media/syncthing' &&
		echo "PASS /media/syncthing came in with /media/immich, by its wanted-by" ||
		echo "FAIL /media/syncthing was not mounted by the play's mount of /media/immich"
	# The passphrase is nowhere in the box's journal, as on three; its file is read by grep -f,
	# so it is in no process list.
	if { printf '%s\n' "$password"; cat <<CHECK; } | ssh_as gavin@127.0.0.1 "sudo -S -p '' bash -s" > /dev/null 2>&1; then
p=\$(mktemp); printf '%s\n' '$luks_password' > "\$p"
journalctl -b --no-pager | grep -qFf "\$p"; r=\$?; rm -f "\$p"; [ "\$r" = 1 ]
CHECK
		echo "PASS the passphrase is not in the box's journal"
	else
		echo "FAIL the passphrase is in the box's journal, or the check could not run"
	fi
	ok=
	for i in $(seq 1 50); do
		if [ "$(root_sh "docker inspect -f '{{.State.Running}}' sim-late")" = true ] &&
			[ "$(root_sh 'docker logs sim-late 2>&1 | grep -cx marker' || true)" -gt "${n:-0}" ]; then
			ok=yes
			break
		fi
		sleep 3
	done
	[ -n "$ok" ] &&
		echo "PASS the container on the array came back by itself: $(root_sh "docker inspect -f 'restarts={{.RestartCount}}' sim-late")" ||
		echo "FAIL the container on the array did not come back: $(root_sh 'docker logs sim-late 2>&1 | tail -n 3')"
	root_sh 'docker rm -f sim-late' > /dev/null || true
}
