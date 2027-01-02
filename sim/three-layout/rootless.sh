#!/bin/bash
set -Eeuo pipefail
export LC_ALL=C
umask 022
trap 'echo "failed $LINENO: $BASH_COMMAND" >&2' ERR
test "$(cat /etc/layout-rehearsal)" = layout-rehearsal
case "$(systemd-detect-virt)" in qemu|kvm) ;; *) exit 1 ;; esac
test "$(getenforce)" = Enforcing
grep '^VERSION_ID="16.1"' /etc/os-release
rpm -q podman container-selinux
disk=/dev/disk/by-id/virtio-TEST-SENDER
test "$(lsblk -dn -o SERIAL "$disk")" = TEST-SENDER
test -z "$(wipefs -n --noheadings "$disk")"
test "$(lsblk -nro NAME "$disk" | wc -l)" = 1
mkfs.btrfs -q "$disk"
mount -o context=system_u:object_r:container_file_t:s0 "$disk" /media/immich
useradd -m -U -u 3101 reader
uid=3101
gid=$(id -g reader)
for file in /etc/subuid /etc/subgid; do
    grep '^reader:' "$file" || echo reader:200000:65536 >>"$file"
done
cd /media/immich
btrfs subvolume create live
chmod 755 live
for pair in "own:$uid:$gid" foreign:4201:4202 admin:0:0; do
    dir=live/${pair%%:*}
    mkdir -m700 "$dir"
    echo "$dir" >"$dir/data"
    chmod 600 "$dir/data"
    setfattr -n user.fixture -v "$dir" "$dir/data"
    chown -R "${pair#*:}" "$dir"
done
echo readable >live/public
chown 4201:4202 live/public
setfacl -m u:4301:r live/public
setfattr -n user.fixture -v shared live/public
btrfs subvolume snapshot -r live snap
snap=$PWD/snap
btrfs property get "$snap" ro | grep -Fx ro=true
stat -c '%n %a %u:%g %C' snap/* snap/*/data
cd /var/tmp
mkdir -m755 image image/{input,proc,sys,dev,etc,run,tmp}
bins=(/usr/bin/{bash,cat,stat,getfacl,getfattr,tar})
mapfile -t libs < <(ldd "${bins[@]}" | awk '{for(i=1;i<=NF;i++) if ($i~/^\// && $i!~/:$/) print $i}' | sort -u)
cp -L --parents "${bins[@]}" "${libs[@]}" image/
opts=(--numeric-owner --acls --xattrs '--xattrs-include=user.*')
manifest() (
    cd "$1"
    stat -c '%n %a %u:%g' . ./* ./*/data
    getfacl -n . ./* ./*/data
    getfattr -d -m '^user\.' . ./* ./*/data
    sha256sum public ./*/data
)
manifest "$snap" >expected
manifest /media/immich/live | diff -u expected -

# Keep the installed executable and loader labels in the service namespace.
namei -l /var/tmp/image/usr/bin/tar /usr/bin/tar
ls -ldZ /var/tmp/image{,/usr,/usr/bin,/usr/bin/tar} /usr/bin/tar
runuser -u reader -- /var/tmp/image/usr/bin/tar --version || echo 'Copied tar failed outside unit'
ldd /usr/bin/tar
mapfile -t runtime < <(ldd /usr/bin/tar | awk '{for(i=1;i<=NF;i++) if ($i~/^\//) print $i}' | sort -u)
runtime+=(/usr/bin/tar)
root=/run/reader-root
mkdir -m755 "$root" "$root"/{usr,input,etc,dev,proc,sys,run,tmp}
mkdir -m700 /run/reader-output
for path in "${runtime[@]}"; do
    stat -Lc '%n %a %u:%g %C' "$path"
    mkdir -p "$root${path%/*}"
    touch "$root$path"
done
ln -s usr/bin "$root/bin"
ls -ldZ "$root" "$root/usr/bin"

# A fixed guest-side command gets only read/search authority in a minimal root.
unit() {
    cat >"/run/systemd/system/$1.service" <<EOF
[Service]
Type=oneshot
User=reader
RootDirectory=$root
BindReadOnlyPaths=$snap:/input ${runtime[*]}
NoNewPrivileges=yes
PrivateNetwork=yes
ProtectSystem=strict
CapabilityBoundingSet=$2
AmbientCapabilities=$2
StandardOutput=truncate:/run/reader-output/$1.tar
StandardError=truncate:/run/reader-output/$1.err
ExecStart=/usr/bin/tar --numeric-owner --acls --xattrs --xattrs-include=user.* -C /input -cf - .
EOF
}
unit incomplete ''
unit snapshot CAP_DAC_READ_SEARCH
systemctl daemon-reload
(
    if systemctl start incomplete.service; then exit 1; fi
    journalctl -b -u incomplete.service --no-pager
    cat /run/reader-output/incomplete.err
    systemctl start snapshot.service || {
        journalctl -b -u snapshot.service --no-pager
        cat /run/reader-output/snapshot.err
        journalctl -b --no-pager -g 'avc:.*denied|AVC.*denied' | tail -30 || true
        if test -f /var/log/audit/audit.log; then
            grep 'avc:.*denied' /var/log/audit/audit.log | tail -30 || true
        fi
        exit 1
    }
    journalctl -b -u snapshot.service --no-pager
    mkdir -m700 restored
    tar "${opts[@]}" -C restored -xpf /run/reader-output/snapshot.tar
    manifest restored | diff -u expected -
    cat expected
    echo 'Restricted reader: mixed metadata and contents restored'
) </dev/null &
reader_pid=$!

loginctl enable-linger reader
systemctl start user@"$uid".service
as_reader() {
    runuser -u reader -- env HOME=/home/reader XDG_RUNTIME_DIR=/run/user/$uid \
        DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus "$@"
}
as_reader cat "$snap/own/data"
if as_reader cat "$snap/foreign/data" 2>host.err; then exit 1; fi
grep 'Permission denied' host.err
as_reader podman info --format '{{.Host.Security.Rootless}} {{.Host.Security.SELinuxEnabled}}' | grep -Fx 'true true'
tar -C image -cf - . | as_reader podman import - localhost/probe
probe() {
    as_reader podman run -i --rm --network=none --cap-drop=all --read-only \
        --security-opt=no-new-privileges -v "$snap:/input:ro" "$@" \
        localhost/probe /usr/bin/bash -se
}
probe <<'EOF'
export PATH=/usr/bin
cat /proc/self/uid_map /proc/self/gid_map
IFS= read -r -d '' label </proc/self/attr/current || test -n "$label"
echo "$label"
[[ $label == *:container_t:* ]]
while read -r _ _ _ _ path flags _; do
    if [[ $path == /input ]]; then echo "$flags"; [[ $flags == ro,* ]]; found=1; fi
done </proc/self/mountinfo
test "${found:-0}" = 1
cd /input
stat -c '%n %a %u:%g' * own/data
getfacl -n public
getfattr -d public own/data
test "$(cat public)" = readable
test "$(cat own/data)" = live/own
test "$(stat -c %u own/data)" = 0
test "$(stat -c %u:%g public)" = 65534:65534
for dir in foreign admin; do
    if msg=$(cat "$dir/data" 2>&1); then exit 1; fi
    echo "$msg"
    [[ $msg == *'Permission denied'* ]]
done
EOF
probe --userns=keep-id <<'EOF'
export PATH=/usr/bin
cd /input
stat -c '%n %u:%g' own/data public
test "$(stat -c %u own/data)" = 3101
test "$(cat own/data)" = live/own
test "$(stat -c %u public)" = 65534
EOF
wait "$reader_pid"
out=/run/reader-output
# Give the rootless process only the prebuilt archive on stdin.
dd if="$out/snapshot.tar" status=none |
    as_reader podman run -i --rm --network=none --cap-drop=all --read-only \
        --security-opt=no-new-privileges localhost/probe /usr/bin/cat |
    dd of="$out/relay.tar" status=none
cmp "$out/snapshot.tar" "$out/relay.tar"
sha256sum "$out/snapshot.tar" "$out/relay.tar"
echo 'Rootless local stdin/stdout relay matched the host archive'
mkdir -m700 relayed
tar "${opts[@]}" -C relayed -xpf /run/reader-output/relay.tar
manifest relayed | diff -u expected -
echo 'Guest restore after rootless relay matched the source'
grep 'foreign.*Permission denied' "$out/incomplete.err"
grep 'admin.*Permission denied' "$out/incomplete.err"
manifest "$snap" | diff -u expected -
manifest /media/immich/live | diff -u expected -
test "$(getenforce)" = Enforcing
echo 'PASS: owner access, DAC denials, overflow IDs and restricted reader'
