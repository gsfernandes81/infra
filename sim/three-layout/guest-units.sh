#!/bin/bash
# Exercise unit conditions with harmless stand-ins for Docker and backup jobs.
set -euo pipefail
trap 'echo "failed: $BASH_COMMAND at line $LINENO" >&2' ERR
cd /var/tmp/three-layout
test "$(cat /etc/layout-rehearsal)" = layout-rehearsal
case "$(systemd-detect-virt)" in qemu|kvm) ;; *) exit 1 ;; esac
test "$(getenforce)" = Enforcing
test "$(id -u)" = 0
disk=/dev/disk/by-id/virtio-TEST-RECEIVER
test "$(lsblk -dn -o SERIAL "$disk")" = TEST-RECEIVER
units=/run/systemd/system
primary=$(systemd-escape -p --suffix=mount /media/immich-backup)
mounts=("$primary" media-samba.mount media-syncthing.mount)
timers=(backup-pull.timer backup-scrub.timer)

for name in docker.service backup-{pull,scrub}.{timer,service}; do
    test "$(systemctl show -p LoadState --value "$name")" = not-found
done
for path in /media/samba /media/syncthing /media/immich-backup; do
    test "$(findmnt -n -M "$path" -o FSROOT)" = "/${path##*/}"
done
umount /media/samba /media/syncthing /media/immich-backup
for name in "${mounts[@]}"; do
    path=$(systemd-escape -u -p "${name%.mount}")
    conf=follow-backup.conf
    if [[ $name == "$primary" ]]; then conf=primary.conf; fi
    {
        cat "$conf"
        printf '[Mount]\nWhat=%s\nWhere=%s\nType=btrfs\nOptions=subvol=%s,nodev,nosuid\n' \
            "$disk" "$path" "${path##*/}"
    } >"$units/$name"
done
for name in "${timers[@]}"; do
    {
        cat follow-backup.conf
        printf '[Timer]\nOnActiveSec=1h\nPersistent=true\n'
    } >"$units/$name"
    printf '[Service]\nExecStart=/usr/bin/true\n' >"$units/${name%.timer}.service"
done
{
    cat docker.conf
    printf '[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/bin/touch /run/docker-started\n'
} >"$units/docker.service"
systemctl daemon-reload

inactive() {
    local name
    for name; do
        test "$(systemctl show -p ActiveState --value "$name")" = inactive
    done
}
activate() {
    systemctl start "$primary"
    for _ in {1..60}; do
        if ! systemctl list-jobs --no-legend | grep -E 'media-.*mount|docker.service|backup-.*timer'; then
            return 0
        fi
        sleep 1
    done
    return 1
}
systemctl start docker.service "${timers[@]}"
inactive "${mounts[@]}" docker.service "${timers[@]}"
test ! -e /run/docker-started
echo "Absent mounts: consumers skipped"
sed -i 's/subvol=samba,/subvol=absent,/' "$units/media-samba.mount"
systemctl daemon-reload
activate
systemctl is-failed --quiet media-samba.mount
inactive docker.service
test ! -e /run/docker-started
echo "Missing Samba: Docker skipped"
systemctl stop "$primary"
systemctl reset-failed media-samba.mount
sed -i 's/subvol=absent,/subvol=samba,/' "$units/media-samba.mount"
systemctl daemon-reload
activate
for name in "${mounts[@]}" docker.service "${timers[@]}"; do
    systemctl is-active --quiet "$name"
done
test -f /run/docker-started
echo "All mounts: consumers started"
systemctl stop "$primary"
inactive "${mounts[@]}" docker.service "${timers[@]}"
echo "Primary stopped: consumers and mounts stopped"
activate
