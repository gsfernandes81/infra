#!/bin/bash
# shellcheck disable=SC2016  # the checks are shell code for sh -c, quoted on purpose
# Runs on the simulated host as root (run-host.sh sends it through gavin's sudo) and prints
# PASS or FAIL per check, reading what to expect from the box's own files, so it serves
# every host. Detail follows a FAIL, indented. What only one host has (its disks, and
# Docker, which on three waits for the array) is in checks-<host>.sh, which run-host.sh
# appends to this file, so it can call docker_checks below.
set -u

check() {
	local name=$1 out
	shift
	if out=$("$@" 2>&1); then
		echo "PASS $name"
	else
		echo "FAIL $name"
		printf '%s\n' "$out" | tail -n 15 | sed 's/^/    /'
	fi
}
show() { printf '$ %s\n' "$*"; "$@" 2>&1 | sed 's/^/  /'; }

# Docker's checks once it runs, called by checks-<host>.sh: a fresh pull, a read of the
# host's data through its context= mount (the first file named marker below /media), and
# the Compose binary.
docker_checks() {
	check "a container runs from a fresh pull into that store" \
		docker run --rm mirror.gcr.io/library/alpine:3.22 true
	check "a container reads the data through the context= mount" sh -c '
		f=$(find /media -maxdepth 2 -name marker | head -n1); [ -n "$f" ] || exit 1
		docker run --rm -v "$(dirname "$f"):/d:ro" mirror.gcr.io/library/alpine:3.22 cat /d/marker'
	check "Compose is upstream's, from /usr/local" sh -c "
		docker info --format '{{range .ClientInfo.Plugins}}{{.Name}} {{.Version}} {{.Path}}{{println}}{{end}}' |
		tee /dev/stderr | grep -q '^compose .* /usr/local/lib/docker/cli-plugins/docker-compose$'"
	check "openSUSE's docker-compose is not installed" sh -c '! rpm -q docker-compose'
}

echo "-- the box"
show sh -c '. /etc/os-release; echo "$PRETTY_NAME"; uname -r; hostname'
# One openSUSE unit is known to fail on a first boot whose rpm database has new keys, ours
# included: import-pubring-from-rpmdb imports them all, then leaves a gpg-agent that
# systemd times out stopping. It is reported as KNOWN, not failed; a second boot is clean.
# Its start job ends only then, so on such a boot multi-user.target, which is ordered after
# it, is reached about 90 s late; sshd, Docker and the tunnels are not ordered after that
# target and start on time.
# The unit fails only when its 90 s stop times out, so wait for the boot to settle first.
systemctl is-system-running --wait >/dev/null 2>&1 || true
f=$(systemctl --failed --no-legend --plain | awk '{print $1}')
if echo "$f" | grep -qx import-pubring-from-rpmdb.service &&
	journalctl -b --no-pager -u import-pubring-from-rpmdb | grep -q "stop-sigterm' timed out"; then
	echo "KNOWN import-pubring-from-rpmdb.service failed stopping its gpg-agent, as openSUSE's does"
	systemctl reset-failed import-pubring-from-rpmdb.service
fi
# And proof the failure stays its own: nothing requires the unit or is bound to it, its
# keyring holds every key the rpm database does, and the only reader of that keyring
# (systemd-importd, for machinectl pull) is shown, installed or not.
show systemctl show import-pubring-from-rpmdb.service \
	-p RequiredBy -p RequisiteOf -p BoundBy -p PartOf -p WantedBy -p TriggeredBy -p Before
show systemctl list-dependencies --reverse --plain import-pubring-from-rpmdb.service
check "nothing requires import-pubring-from-rpmdb or is bound to it" sh -c '
	systemctl show import-pubring-from-rpmdb.service -p RequiredBy -p RequisiteOf -p BoundBy -p PartOf |
		tee /dev/stderr | grep -vqE "^[A-Za-z]+=$" && exit 1 || exit 0'
check "its keyring holds every key in the rpm database" sh -c '
	k=$(gpg --no-options --homedir "$(mktemp -d)" --no-default-keyring \
		--keyring /etc/systemd/import-pubring.gpg --list-keys --with-colons 2>/dev/null | grep -c "^pub")
	r=$(rpm -q gpg-pubkey | wc -l); echo "keyring $k, rpm database $r"
	gpgconf --kill gpg-agent 2>/dev/null
	[ "$k" -gt 0 ] && [ "$k" -eq "$r" ]'
show sh -c 'rpm -q systemd-container; command -v machinectl || echo "no machinectl"'
check "systemd reached running, nothing failed" sh -c '
	s=$(systemctl is-system-running --wait); f=$(systemctl --failed --no-legend --plain)
	echo "state: $s"; echo "$f"
	for u in $(echo "$f" | awk "{print \$1}"); do journalctl -b --no-pager -u "$u" | tail -n 12; done
	[ "$s" = running ] && [ -z "$f" ]'
# Which address is up is the harness's to judge: from the play's second reboot on, only the
# host's sim_address is accepted: one's static address, three's lease.
show ip -4 -br addr
show nmcli -f NAME,DEVICE,ACTIVE,FILENAME connection show
show sh -c 'journalctl -b -u NetworkManager --no-pager | grep -iE "policy|activation|keyfile|wired|initrd" | tail -n 15'
check "SELinux enforces" sh -c '[ "$(getenforce)" = Enforcing ]'

echo "-- users and sudo"
check "gavin keeps his uid and gid, ${EXPECT_UID:?}:${EXPECT_GID:?}" sh -c '
	id gavin; [ "$(id -u gavin):$(id -g gavin)" = "$EXPECT_UID:$EXPECT_GID" ]'
check "gavin's shell is fish" sh -c 'getent passwd gavin | tee /dev/stderr | grep -q ":/usr/bin/fish$"'
check "gavin's sudo asks for his own password" sh -c 'sudo -l -U gavin | tee /dev/stderr | grep -q "!targetpw"'
check "root has a password, for the console" sh -c 'passwd -S root | tee /dev/stderr | grep -qE "^root P"'
check "root has no ssh key" sh -c '! test -s /root/.ssh/authorized_keys'

echo "-- sshd"
show sh -c 'sshd -T | grep -E "^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|allowtcpforwarding|permitopen) "'
check "sshd refuses root, passwords and keyboard-interactive" sh -c '
	t=$(sshd -T); echo "$t" | grep -qx "permitrootlogin no" && echo "$t" | grep -qx "passwordauthentication no" &&
	echo "$t" | grep -qx "kbdinteractiveauthentication no"'

echo "-- data mounts, one per fstab entry below /media and for Docker's store"
# Not a noauto entry, which no boot mounts: three's array waits for its passphrase.
awk '($2 ~ "^/media/" || $2 == "/var/lib/docker") && $4 !~ /(^|,)noauto(,|$)/ { print $2 }' /etc/fstab | while read -r m; do
	check "$m is mounted, by subvolid" sh -c "findmnt -no SOURCE,OPTIONS '$m' | tee /dev/stderr | grep -q subvolid="
done
# Data entries only: the image's own root entries use subvol= and are always mounted.
check "no data entry names a subvol=, which health-checker's plugin would act on" sh -c '
	! awk '\''$2 ~ "^/media/" || $2 == "/var/lib/docker" || $2 == "/mnt"'\'' /etc/fstab |
		grep -E "[[:space:],]subvol="'
if awk '$3 == "swap"' /etc/fstab | grep -q .; then
	check "swap on the SSD is on" sh -c 'swapon --show --noheadings | tee /dev/stderr | grep -q "^/dev/sd"'
fi
if [ -e /etc/systemd/zram-generator.conf ]; then
	check "zram swap is on, ahead of the SSD's" sh -c '
		swapon --show=NAME,PRIO --noheadings | tee /dev/stderr | grep -qE "^/dev/zram0 +100$"'
fi
check "the bare /media refuses a write" sh -c '! touch /media/sim-write-test 2>/dev/null'
# The play makes them in its package snapshot; a service user (three's backup) must reach
# its mount through them.
check "the directories above each /media mount are 0755" sh -c '
	for m in $(awk "\$2 ~ \"^/media/\" { print \$2 }" /etc/fstab); do
		d=$(dirname "$m"); stat -c "%a %n" "$d"; [ "$(stat -c %a "$d")" = 755 ] || exit 1
	done'
show findmnt -no TARGET,OPTIONS /var/lib/docker
show findmnt -no TARGET,OPTIONS /media/torrents
check "no mount was refused for differing SELinux options on one superblock" \
	sh -c '! journalctl -k -b --no-pager | grep -i "same superblock"'
show stat -c '%C %n' /var/lib/docker /var/lib/docker/containerd

echo "-- the two ways in"
check "cloudflared is the pinned binary, enabled" sh -c '
	/usr/local/bin/cloudflared --version | tee /dev/stderr | grep -q "version ${EXPECT_CLOUDFLARED:?} " &&
	systemctl is-enabled cloudflared'
# A new host's tunnel is made after its first boot, so until its config is installed the
# unit is skipped by its condition, not failed (hosts/three/leap/system/cloudflared.service).
if [ -e /etc/cloudflared/config.yml ] || [ "${EXPECT_NEW_HOST:-}" != yes ]; then
	check "the tunnel's ingress validates" \
		/usr/local/bin/cloudflared tunnel --config /etc/cloudflared/config.yml ingress validate
else
	check "a new host's cloudflared waits for its config, skipped and not failed" sh -c '
		r=$(systemctl show -p ConditionResult --value cloudflared); echo "condition: $r"; [ "$r" = no ]'
fi
show systemctl status cloudflared --no-pager --lines 3
# Tailscale's packages carry no vendor, so the signing key is what tells them from
# openSUSE's: Tailscale's is 458CA832957F5868 (leap/README.md).
check "tailscaled runs, signed by Tailscale's key" sh -c '
	systemctl is-active tailscaled &&
	rpm -q --qf "%{VERSION} %{RSAHEADER:pgpsig}\n" tailscale | tee /dev/stderr | grep -qi 458ca832957f5868'
show sh -c 'firewall-cmd --list-all 2>&1 | head -n 10'

echo "-- reboots and updates are the owner's"
check "the Pi's boot firmware is locked" sh -c '
	l=$(zypper --non-interactive locks); echo "$l"
	for p in "u-boot-rpi\*" "raspberrypi-firmware\*" "raspberrypi-eeprom\*"; do
		echo "$l" | grep -q "$p" || exit 1
	done'
check "the update timer is masked" sh -c '
	s=$(systemctl is-enabled transactional-update.timer); echo "$s"; [ "$s" = masked ]'
check "rebootmgr's strategy is off" sh -c 'rebootmgrctl get-strategy | tee /dev/stderr | grep -q off'
check "jeos-firstboot is masked" sh -c '[ "$(systemctl is-enabled jeos-firstboot.service)" = masked ]'
check "the update recipes are there for every login" grep -q 'Updates on this box are by hand' /etc/motd.d/50-infra-updates
check "the first boot kept its log, from start to done" sh -c '
	f=/var/log/infra-firstboot.log; tail -n 3 "$f"
	grep -q "firstboot: starting $(hostname)" "$f" && grep -q "firstboot: done" "$f"'

echo "-- the checkout and the carry-over"
check "the checkout is gavin's" sh -c '[ "$(stat -c %U /home/gavin/infra)" = gavin ] && git -C /home/gavin/infra log --oneline -1'
# The play moves what Combustion staged into place, then removes the stage.
check "/root/carry is gone" test ! -e /root/carry
if [ "${EXPECT_NEW_HOST:-}" = yes ]; then
	# make-stick --new carries none of these: they belong to the box it ran on.
	check "a new host carries no .env and no secrets directory" sh -c '
		! ls /home/gavin/infra/deployments/*/.env /home/gavin/.*-secrets 2>/dev/null'
else
	check "each .env is in place at 0600" sh -c '
		n=0; for f in /home/gavin/infra/deployments/*/.env; do
			[ -e "$f" ] || continue; n=$((n+1)); stat -c "%a %U %n" "$f"; [ "$(stat -c %a "$f")" = 600 ] || exit 1
		done; [ "$n" -gt 0 ]'
	# Each file a deployment's .env names as TUNNEL_CREDENTIALS is 65532's at 0600, the
	# cloudflared image's user, or that deployment's sidecar cannot read it; everything else in
	# a secrets directory is gavin's. One is required for each of the host's deployments whose
	# compose.yaml asks for one, so the check cannot pass on a .env it failed to read.
	# A host whose deployments ask for none (zero) carries no secrets directory at all.
	check "each tunnel's credentials are 65532's at 0600, all else gavin's" sh -c '
		creds=$(sed -nE "s/^TUNNEL_CREDENTIALS=//p" /home/gavin/infra/deployments/*/.env)
		want=$(grep -l TUNNEL_CREDENTIALS /home/gavin/infra/hosts/$(hostname)/*/compose.yaml | wc -l)
		ls -ld /home/gavin/.*-secrets 2>/dev/null || [ "$want" = 0 ] || exit 1
		[ "$(echo "$creds" | grep -c .)" = "$want" ] || { echo "$want wanted, found: $creds"; exit 1; }
		for c in $creds; do
			stat -c "%u %g %a %n" "$c"
			[ "$(stat -c "%u %g %a" "$c")" = "65532 65532 600" ] || exit 1
		done
		for f in $(find /home/gavin/.*-secrets 2>/dev/null); do
			case " $(echo $creds) " in *" $f "*) continue ;; esac
			[ "$(stat -c %U "$f")" = gavin ] || { echo "not gavin'"'"'s: $f"; exit 1; }
		done'
fi
# By name, from the host's own list: a tar waiting in /root/volumes, or, once the runbook has
# restored it (leap/README.md), the volume itself. A Compose label alone would also pass a
# volume Compose made empty, the failure the tar is carried to prevent.
if [ -f "/home/gavin/infra/hosts/$(hostname)/leap/volumes" ]; then
	check "each carried volume waits in /root/volumes, or is restored" sh -c '
		n=0
		for vol in $(grep -vE "^\s*(#|$)" /home/gavin/infra/hosts/$(hostname)/leap/volumes); do
			n=$((n+1))
			if [ -f "/root/volumes/$vol.tar" ]; then echo "waiting: $vol"
			elif docker volume inspect "$vol" >/dev/null 2>&1; then echo "restored: $vol"
			else echo "missing: $vol"; exit 1; fi
		done; [ "$n" -gt 0 ]'
fi
if [ -e /etc/cloudflared/config.yml ] || [ "${EXPECT_NEW_HOST:-}" != yes ]; then
	check "the tunnel credentials are there, and root's alone" sh -c '
		ls /etc/cloudflared/*.json >/dev/null 2>&1 &&
		! stat -c "%a %U %n" /etc/cloudflared/*.json | tee /dev/stderr | grep -v "^600 root"'
fi
