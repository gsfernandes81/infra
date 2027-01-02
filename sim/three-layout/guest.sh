#!/bin/bash
# Disposable QEMU guest only. The host supplies synthetic
# virtio disks and copies the fixtures to /var/tmp/three-layout.
set -Eeuo pipefail
trap 'echo "failed: $BASH_COMMAND at line $LINENO" >&2' ERR
export LC_ALL=C
cd /var/tmp/three-layout
test "$(cat /etc/layout-rehearsal)" = layout-rehearsal
case "$(systemd-detect-virt)" in qemu|kvm) ;; *) exit 1 ;; esac
test "$(getenforce)" = Enforcing
test "$(id -u)" = 0
disk=/dev/disk/by-id/virtio-TEST-RECEIVER
source_disk=/dev/disk/by-id/virtio-TEST-SENDER
for dev in "$disk" "$source_disk"; do
    test -b "$dev"
    test "$(lsblk -dn -o SERIAL "$dev")" = "${dev##*/virtio-}"
done
context=system_u:object_r:container_file_t:s0
old=/media/backup
new=/media/immich-backup
src=/media/immich
backup=/etc/snapper/configs/received-immich
updated=/usr/local/bin/rsync-3.5.3

init() {
    for dev in "$disk" "$source_disk"; do
        test -z "$(wipefs -n --noheadings "$dev")"
        test "$(lsblk -nro NAME "$dev" | wc -l)" = 1
    done
    mkfs.btrfs -q "$disk"
    mkfs.btrfs -q "$source_disk"
    mount -o context="$context" "$disk" "$old"
    mount -o context="$context" "$source_disk" "$src"
    for name in backup restore; do
        id "$name" &>/dev/null || useradd -U -M "$name"
    done
    mkdir "$old/immich" "$old/immich/state"
    for sub in samba syncthing immich/current immich/current/.snapshots; do
        btrfs subvolume create "$old/$sub"
    done
    chown backup:backup "$old/immich/"{current,state}
    chmod 754 "$old/immich/current/.snapshots"
    touch "$old/samba/share" "$old/syncthing/config"
    mkdir -p "$src/.snapshots/1/snapshot"
    local marker=$src/.snapshots/1/snapshot/marker
    echo first >"$marker"
    chmod 640 "$marker"
    setfattr -n user.fixture -v preserved "$marker"
    setfacl -m u:backup:r "$marker"
    chmod 754 "$src/.snapshots"
    cp snapper-config-received-immich "$backup"
    cp rsyncd-backup.conf /etc/rsyncd-backup.conf
    cp rsyncd-restore.conf /etc/rsyncd-restore.conf
    install -D -m440 sudoers-backup /etc/sudoers.d/60-backup
    restorecon /etc/sudoers.d/60-backup
    visudo -cf /etc/sudoers.d/60-backup
}

identity() {
    local base=$1
    for path in "$base/current" "$base/current/.snapshots" "$base/current/.snapshots/1/snapshot"; do
        btrfs inspect-internal rootid "$path"
    done
    btrfs property get "$base/current/.snapshots/1/snapshot" ro
    cat "$base/current/.snapshots/1/snapshot/marker"
}

split() {
    mountpoint -q "$old"
    identity "$old/immich" >before
    cmp "$old/immich/state/pulled" "$old/immich/last-pulled"
    umount "$old"
    mount -o subvolid=5 "$disk" "$old"
    stat -c '%n %C' "$old"/{syncthing,samba,immich/current/marker}
    btrfs subvolume create "$old/immich-backup"
    cp -a "$old/immich/"{state,last-pulled} "$old/immich-backup/"
    mv --no-copy -T "$old/immich/current" "$old/immich-backup/current"
    umount "$old"
    for path in "$new" /media/syncthing /media/samba; do
        mount -o "subvol=${path##*/},nodev,nosuid,noatime" "$disk" "$path"
        findmnt -n -M "$path" -o TARGET,FSROOT,OPTIONS
    done
    identity "$new" >after
    diff before after
    cmp "$new/state/pulled" "$new/last-pulled"
    sed "s|$old/immich|$new|g" snapper-config-received-immich >"$backup"
}

labels() {
    local snaps=$new/current/.snapshots
    mountpoint -q "$new"
    # The guest's private file-context database is discarded with the overlay.
    local rules=/etc/selinux/targeted/contexts/files/file_contexts.local
    cat file_contexts.local >>"$rules"
    restorecon -RF /media/samba /media/syncthing
    restorecon -RF -e "$snaps" "$new"
    restorecon -RF -e "$snaps/1/snapshot" "$snaps"
    for path in /media/samba/share /media/syncthing/config "$new" "$new/current/marker" \
            "$snaps" "$snaps/1/info.xml"; do
        stat -c '%n %C' "$path"
        matchpathcon -V "$path"
    done
    snapper --no-dbus -c received-immich list
}

reverse() {
    mountpoint -q "$new"
    umount /media/samba /media/syncthing "$new"
    mount -o subvolid=5 "$disk" "$old"
    test ! -e "$old/immich/current"
    mv --no-copy -T "$old/immich-backup/current" "$old/immich/current"
    cp -a "$old/immich-backup/"{state,last-pulled} "$old/immich/"
    umount "$old"
    mount -o context="$context" "$disk" "$old"
    cp snapper-config-received-immich "$backup"
    cp rsyncd-restore.conf /etc/rsyncd-restore.conf
    identity "$old/immich" >reversed
    diff before reversed
    cmp "$old/immich/state/pulled" "$old/immich/last-pulled"
    snapper --no-dbus -c received-immich list
}

pull() {
    local dest=$1 n=$2
    local client=$updated
    if [[ $dest == "$old/immich" ]]; then client=/usr/bin/rsync; fi
    transfer "$dest/current" "$n" "$client" --inplace
    echo "$n 2027-01-02T00:00:00" >"$dest/state/pulled"
    chown backup:backup "$dest/state/pulled"
    snapper --no-dbus -c received-immich create --description "pulled $n" --print-number
    cp "$dest/state/pulled" "$dest/last-pulled"
    snapper --no-dbus -c received-immich list
}

transfer() {
    local dest=$1 n=$2 client=$3
    shift 3
    runuser -u backup -- "$client" -aHAX --numeric-ids --fake-super --munge-links \
        --delete "$@" --exclude=/.snapshots --filter='P /.snapshots' \
        -e "$PWD/send" "fixture::snapshots/$n/snapshot/" "$dest/"
}

acl_control() {
    local dir saved
    for variant in packaged updated; do
        dir=$new/$variant
        install -d -o backup -g backup "$dir"
        transfer "$dir" 1 /usr/bin/rsync --inplace
        saved=$(getfattr --only-values -n user.rsync.%aacl "$dir/marker" | base64)
        test -n "$saved"
        if [[ $variant == packaged ]]; then
            transfer "$dir" 2 /usr/bin/rsync --inplace
        else
            transfer "$dir" 2 "$updated" --inplace
        fi
        cmp "$src/.snapshots/2/snapshot/marker" "$dir/marker"
        getfattr -d -m '^(security\.selinux|user\.)' "$dir/marker"
        if [[ $variant == packaged ]]; then
            getfattr -d -m '^user\.rsync\.%aacl$' "$dir/marker" >inplace.attrs
            test ! -s inplace.attrs
            echo 'Negative control: packaged rsync --inplace lost the saved ACL'
        else
            test "$(getfattr --only-values -n user.rsync.%aacl "$dir/marker" | base64)" = "$saved"
            echo 'rsync 3.5.3 --inplace retained the saved ACL'
        fi
    done
}

restore_sample() {
    local dest=$1 n=$2 mode=$3 scratch sample original rc=0
    local -a opts=()
    scratch=$(mktemp -d /root/sample.XXXXXXXX)
    sample=$dest/current/.snapshots/$n/snapshot/marker
    original=$src/.snapshots/$n/snapshot/marker
    stat -c '%n %C' "$original" "$sample"
    getfattr --absolute-names -d -m '^(security\.selinux|user\.)' "$original" "$sample"
    sed "s|^path = .*|path = $dest|" rsyncd-restore.conf >/etc/rsyncd-restore.conf
    if [[ $mode == candidate || $mode == policy ]]; then
        echo 'filter = -x security.selinux' >>/etc/rsyncd-restore.conf
    fi
    if [[ $mode == policy ]]; then
        # Only for a known, uniformly labelled synthetic source with no saved label.
        getfattr -d -m '^user\.rsync\.security\.selinux$' "$sample" >"$scratch/attrs"
        test ! -s "$scratch/attrs"
        opts=(--filter='-x security.selinux' --filter='-x system.*')
    fi
    rsync -aHAX --numeric-ids "${opts[@]}" -e "$PWD/restore" \
        "fixture::immich/current/.snapshots/$n/snapshot/marker" "$scratch/sample" 2>"$scratch/log" || rc=$?
    cat "$scratch/log"
    printf 'restore %s snapshot %s: rc=%s\n' "$mode" "$n" "$rc"
    if [[ $mode == original ]]; then
        test "$rc" = 23
        grep -q 'fremovexattr.*security.selinux.*Permission denied' "$scratch/log"
        return
    fi
    test "$rc" = 0
    if [[ $mode == policy ]]; then
        printf '%s/sample %s\n' "$scratch" "$context" >"$scratch/contexts"
        setfiles -F "$scratch/contexts" "$scratch/sample"
    fi
    stat -c '%n %C' "$scratch/sample"
    cmp "$original" "$scratch/sample"
    diff <(stat -c '%u:%g %a %s %y' "$original") <(stat -c '%u:%g %a %s %y' "$scratch/sample")
    diff <(getfacl -cn "$original") <(getfacl -cn "$scratch/sample")
    test "$(getfattr --only-values -n user.fixture "$scratch/sample")" = preserved
    test "$(stat -c %C "$original")" = "$(stat -c %C "$scratch/sample")"
    if [[ $mode == candidate ]]; then
        test "$(getfattr --only-values -n user.rsync.security.selinux "$sample" | tr -d '\0')" = \
            "$(stat -c %C "$original")"
    fi
    echo "Verified sample bytes, ownership, mode, mtime, ACL, user xattr and SELinux label"
}

case "$1" in
    init) init ;;
    split) split ;;
    labels) labels ;;
    acl-control) acl_control ;;
    reverse) reverse ;;
    next)
        cp -a "$src/.snapshots/1" "$src/.snapshots/2"
        echo 'second version' >"$src/.snapshots/2/snapshot/marker"
        pull "$new" 2 ;;
    labelled)
        umount "$src"
        mount "$source_disk" "$src"
        cp -a "$src/.snapshots/2" "$src/.snapshots/3"
        echo 'third version with explicit labels' >"$src/.snapshots/3/snapshot/marker"
        chcon -R "$context" "$src/.snapshots/3/snapshot"
        getfattr -n security.selinux "$src/.snapshots/3/snapshot/marker"
        pull "$new" 3 ;;
    repeat)
        cp -a "$src/.snapshots/3" "$src/.snapshots/4"
        echo 'fourth version, same ACL and source context' >"$src/.snapshots/4/snapshot/marker"
        pull "$new" 4 ;;
    pull) pull "$2" "$3" ;;
    restore) restore_sample "$2" "$3" "$4" ;;
    *) exit 2 ;;
esac
