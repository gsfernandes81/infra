#!/bin/bash
# Start only against new overlays. No host mounts or connections to real hosts.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
files=$here/../../ansible/roles/backup/files
export SIM_OS=leap
# shellcheck source=../microos/lib.sh
source "$here/../microos/lib.sh"
test "$(id -u)" != 0
umask 077
work=$(mktemp -d)
cd "$work"
cleanup() {
    if [[ -s vm.pid ]]; then
        kill "$(cat vm.pid)" 2>/dev/null || true
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
curl -fsSL --retry 3 https://download.samba.org/pub/rsync/src/rsync-3.5.3.tar.gz -o rsync.tar.gz
# Published digest of the v3.5.3 release asset on github.com/RsyncProject/rsync.
echo '5e7bf581746e89bceb8f07ee0737e8e507ce8502a939354a24da1411c4dc8446  rsync.tar.gz' | sha256sum -c -
fetch_image
qemu-img create -q -f qcow2 synthetic.qcow2 3G
qemu-img create -q -f qcow2 sender.qcow2 2G
mkdir -p cfg/combustion
ssh-keygen -q -t ed25519 -N '' -f key
ssh-keygen -q -t ed25519 -N '' -f cfg/combustion/host
cp key.pub cfg/combustion/authorized_keys
install -m755 "$here/combustion" cfg/combustion/script
mke2fs -q -t ext4 -L combustion -d cfg combustion.img 64M
port=${SIM_PORT:-42681}
printf '[127.0.0.1]:%d %s\n' "$port" "$(cat cfg/combustion/host.pub)" >known
qemu-system-x86_64 -enable-kvm -cpu host -m 4096 -smp 2 \
    -drive file=disk.qcow2,if=none,id=sys,format=qcow2 -device virtio-blk-pci,drive=sys,bootindex=0 \
    -drive file=combustion.img,if=virtio,format=raw \
    -drive file=synthetic.qcow2,if=none,id=test,format=qcow2 -device virtio-blk-pci,drive=test,serial=TEST-RECEIVER \
    -drive file=sender.qcow2,if=none,id=sender,format=qcow2 -device virtio-blk-pci,drive=sender,serial=TEST-SENDER \
    -netdev "user,id=n0,hostfwd=tcp:127.0.0.1:$port-:22" \
    -device virtio-net-pci,netdev=n0,romfile= -display none -monitor none \
    -serial file:serial.log -pidfile vm.pid -daemonize
guest() {
    ssh -F /dev/null -T -i key -o IdentitiesOnly=yes -o BatchMode=yes \
        -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$work/known" \
        -o ConnectTimeout=10 -p "$port" root@127.0.0.1 "$@"
}
for _ in {1..180}; do
    if guest true 2>/dev/null; then break; fi
    [[ -s vm.pid ]] || break
    sleep 5
done
guest 'cat /etc/layout-rehearsal; getenforce; rpm -q rsync snapper btrfsprogs; uname -r' ||
    { tail -40 serial.log; exit 1; }
guest 'set -e
    grep -Fxq layout-rehearsal /etc/layout-rehearsal
    install -d -o nobody -m700 /var/tmp/build-rsync
    cd /var/tmp/build-rsync
    runuser -u nobody -- tar -xzf - --strip-components=1
    runuser -u nobody -- ./configure --disable-md2man --enable-acl-support --enable-xattr-support >configure.log ||
        { tail -40 configure.log; exit 1; }
    runuser -u nobody -- make -s -j2 rsync
    install -m755 rsync /usr/local/bin/rsync-3.5.3
    restorecon /usr/local/bin/rsync-3.5.3
    /usr/local/bin/rsync-3.5.3 --version' <rsync.tar.gz
tar -cf - -C "$here" guest.sh guest-units.sh send restore file_contexts.local primary.conf follow-backup.conf docker.conf \
    -C "$files/receiver" snapper-config-received-immich rsyncd-restore.conf \
    -C "$files/sender" rsyncd-backup.conf sudoers-backup |
    guest 'set -e; mkdir -m755 /var/tmp/three-layout; cd /var/tmp/three-layout; tar --no-same-owner -xf -; chmod 755 send restore guest.sh'
guest 'cd /var/tmp/three-layout && bash -se' <"$here/rehearse.sh"
