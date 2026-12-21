# shellcheck shell=bash
# shellcheck disable=SC2016  # the checks are shell code for sh -c, quoted on purpose
# zero's own checks, appended to checks.sh by run-host.sh, so check, show and
# docker_checks are defined: the array assembled, opened by the unlock play (host/zero.sh runs
# it before these), Docker on its new store, the carry-over only zero has, the backup
# source, and its hourly snapshot.

echo "-- the array"
check "both bcache devices are attached to the cache, writethrough" sh -c '
	n=0
	for d in /sys/block/bcache*/bcache; do
		n=$((n + 1)); s=$(cat "$d/state"); m=$(cat "$d/cache_mode"); echo "$d: $s, $m"
		case "$s" in clean | dirty) ;; *) exit 1 ;; esac
		case "$m" in *"[writethrough]"*) ;; *) exit 1 ;; esac
	done
	[ "$n" = 2 ]'
check "both members are open, LUKS2, their units active" sh -c '
	for n in data-4 WX12D96442JJ; do
		u=$(systemd-escape --template=systemd-cryptsetup@.service "$n")
		systemctl is-active "$u" && cryptsetup status "$n" | tee /dev/stderr | grep -q "type: *LUKS2" || exit 1
	done'
check "crypttab names no key file, and both lines are noauto" sh -c '
	grep -v "^#" /etc/crypttab | tee /dev/stderr | awk "NF { n++; if (\$3 != \"none\" || \$4 !~ /(^|,)noauto(,|\$)/) bad = 1 } END { exit !(n == 2 && !bad) }"'
check "the array is btrfs RAID1 on its two devices, none missing" sh -c '
	s=$(btrfs filesystem show 813c830a-0892-41e8-b39b-32d661c79e2c); echo "$s"
	echo "$s" | grep -q "Total devices 2" && ! echo "$s" | grep -qi missing &&
	btrfs filesystem df /media/immich | tee /dev/stderr | grep -q "^Data, RAID1"'
check "/media/immich is subvolume 281, with zero's context=" sh -c '
	findmnt -no OPTIONS /media/immich | tee /dev/stderr | grep "subvolid=281," |
		grep -q "context=\"\?system_u:object_r:container_file_t:s0"'
check "/media/syncthing is subvolume 278, with zero's context=" sh -c '
	findmnt -no OPTIONS /media/syncthing | tee /dev/stderr | grep "subvolid=278," |
		grep -q "context=\"\?system_u:object_r:container_file_t:s0"'

echo "-- Docker"
check "Docker runs, on the new store on the SSD" sh -c '
	systemctl is-active docker && findmnt -no SOURCE /var/lib/docker | tee /dev/stderr | grep -q "\[/var-lib-docker-leap\]$"'
docker_checks

echo "-- the carry-over only zero has"
# The carried file holds a key of the run's that tailscaled keeps when it writes the file back,
# so a state it made afresh, at a path the first boot's write never reached, fails this.
check "the carried Tailscale state is in /var/lib/tailscale after the reboots" sh -c '
	ls -lZ /var/lib/tailscale/tailscaled.state &&
	jq -e ".\"_sim-marker\" == \"c2lt\"" /var/lib/tailscale/tailscaled.state'
check "root's restore key and three's host key are in place, root's" sh -c '
	stat -c "%a %U %n" /root/.ssh/restore /root/.ssh/restore.pub | tee /dev/stderr | tr "\n" " " |
		grep -q "^600 root /root/.ssh/restore 644 root /root/.ssh/restore.pub $" &&
	t=$(awk "/^tailnet_addresses:/ { f = 1; next } f && /^[^[:space:]]/ { f = 0 } f && \$1 == \"three:\" { print \$2 }" \
		/home/gavin/infra/ansible/group_vars/all.yml) && ssh-keygen -F "$t" -f /root/.ssh/known_hosts'
check "no secrets directory came across, as make-stick refuses one on zero" sh -c '
	! ls -d /home/gavin/.*-secrets 2>/dev/null'

echo "-- the backup source"
check "backup has a real shell, no password, and root's home and .ssh" sh -c '
	getent passwd backup | tee /dev/stderr | grep -q ":/home/backup:/bin/bash$" &&
	passwd -S backup | tee /dev/stderr | grep -qE "^backup (L|LK) " &&
	[ "$(stat -c "%U %a" /home/backup /home/backup/.ssh | sort -u)" = "root 755" ] &&
	stat -c "%a %U %n" /home/backup/.ssh/authorized_keys | tee /dev/stderr | grep -q "^644 root "'
check "firewalld lets Syncthing through" sh -c 'firewall-cmd --list-services | tee /dev/stderr | grep -qw syncthing'
# immich is in no SNAPPER_CONFIGS: snapperd is refused a directory on the array's
# container_file_t mount, which this check's first run, on 2026-11-26, read in the audit
# log below with immich listed. So zero's own unit takes the snapshot with --no-dbus, as
# three's does (docs/decisions.md § The files, snapper).
check "immich is in no SNAPPER_CONFIGS, so snapperd leaves it alone" sh -c '
	grep "^SNAPPER_CONFIGS=" /etc/sysconfig/snapper | tee /dev/stderr | grep -vqw immich'
check "zero's hourly snapshot timer is enabled and waiting" sh -c '
	systemctl is-enabled snapper-immich.timer && systemctl is-active snapper-immich.timer'

# The hour's run, started as the timer starts it, on the array as the box mounts it.
timeline() { snapper --no-dbus --csvout -c immich list --columns number,description | grep -c ',timeline$'; }
since=$(date +%s)
before=$(timeline)
show systemctl start snapper-immich.service
after=$(timeline)
check "snapper-immich took a timeline snapshot of immich, $before before, $after after" \
	sh -c "[ $after -gt $before ] && [ \"\$(systemctl show -p Result --value snapper-immich.service)\" = success ]"
show sh -c "journalctl --since @$since --no-pager -u snapper-immich | tail -n 6"
# Where a denial would be read: the journal, and auditd's log where auditd runs, which is
# where the snapperd denial above was found while the journal held none.
show sh -c 'systemctl is-active auditd; journalctl -b --no-pager | grep -ci "avc:"'
check "SELinux enforced and denied snapper nothing" sh -c "
	[ \"\$(getenforce)\" = Enforcing ] || exit 1
	d=\$({ journalctl --since @$since --no-pager; ausearch --input-logs -m avc -ts recent 2>/dev/null; } |
		grep -i 'avc: *denied' | grep -i snapper); echo \"\$d\"; [ -z \"\$d\" ]"

# On disk, not through the mount: context= makes every file read as container_file_t
# whatever it holds, so the array's trees are read off the device for a security.selinux
# item. A file written through a container and snapper's snapshot are what Leap wrote
# there. The same read of /home, which the first boot labelled, must find some, or the
# read proves nothing.
show docker run --rm -v /media/syncthing:/d docker.io/library/alpine:3.22 sh -c 'echo leap > /d/sim-written-on-leap'
sync
home_dev=$(findmnt -no SOURCE /home | sed 's/\[.*//')
home_id=$(btrfs subvolume show /home | awk '/Subvolume ID:/ { print $3 }')
check "the label read finds the labels the first boot wrote under /home" sh -c "
	n=\$(btrfs inspect-internal dump-tree -t $home_id $home_dev | grep -c 'name: security.selinux'); echo \"\$n\"; [ \"\$n\" -gt 0 ]"
check "no file on the array holds an SELinux label, so the array reads the same on any system" sh -c "
	n=\$(btrfs inspect-internal dump-tree /dev/mapper/data-4 | grep -c 'name: security.selinux'); echo \"\$n\"; [ \"\$n\" = 0 ]"
