#!/bin/bash
# Start only against new overlays. No host mounts or connections to real hosts.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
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
fetch_image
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
guest 'umask 077; cat >/root/probe && bash /root/probe' <"$here/rootless.sh" || { tail -40 serial.log; exit 1; }
