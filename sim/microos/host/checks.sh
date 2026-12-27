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
# Which address is up is the harness's to judge: from the activation reboot on, only the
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
check "the tunnel's ingress validates" /usr/local/bin/cloudflared tunnel --config /etc/cloudflared/config.yml ingress validate
show systemctl status cloudflared --no-pager --lines 3
# Tailscale's packages carry no vendor, so the signing key is what tells them from
# openSUSE's: Tailscale's is 458CA832957F5868.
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
check "no managed infrastructure checkout" test ! -e /home/gavin/infra
check "installed environments and tunnel credentials retain ownership and mode" sh -c '
	n=0
	for env in /opt/infra/*/.env; do
		[ "$(stat -c "%U:%G:%a" "$env")" = root:root:600 ] || exit 1
		if grep -q ^TUNNEL_ID= "$env"; then
			n=$((n+1))
			[ "$(stat -c "%u:%g:%a" "${env%/*}/tunnel.json")" = 65532:65532:600 ] || exit 1
		fi
	done
	[ "$n" = "${EXPECT_CREDS:?}" ]'
check "host tunnel credentials remain private" sh -c '
	[ "$(stat -c "%a %U" /etc/cloudflared/$(hostname).json)" = "600 root" ]'
