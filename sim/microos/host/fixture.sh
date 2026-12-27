#!/bin/bash
# Disposable KVM guest only. Seed existing identities and access for the
# installed-host tests. No fleet media, private keys or live state as inputs.
set -euo pipefail
host=$(cat hostname)
uid=$(cat uid)
echo "$host" > /etc/hostname
for d in /home /usr/local; do findmnt -n "$d" >/dev/null || mount "$d"; done
groupadd -g "$uid" gavin
useradd -m -u "$uid" -g gavin -s /bin/bash gavin
for user in gavin root; do printf '%s:%s\n' "$user" "$(cat "fixture/shadow/$user")" | chpasswd -e; done
install -d -m 700 -o gavin -g gavin /home/gavin/.ssh
install -m 600 -o gavin -g gavin fixture/gavin/authorized_keys /home/gavin/.ssh/
install -m 600 fixture/ssh/ssh_host_ed25519_key /etc/ssh/
install -m 644 fixture/ssh/ssh_host_ed25519_key.pub /etc/ssh/
install -D -m 644 sshd-infra.conf /etc/ssh/sshd_config.d/10-infra.conf
install -D -m 440 sudoers-gavin /etc/sudoers.d/50-gavin
visudo -cf /etc/sudoers.d/50-gavin >/dev/null 2>&1
# An installed host has automatic updates masked before boot. Masking a
# running timer during setup can leave it failed after a manager reload.
systemctl mask transactional-update.timer
systemctl enable sshd.service
install -D -m 600 "fixture/cloudflared/$host.json" "/etc/cloudflared/$host.json"
install -d /etc/infra
rpm -qa --qf '%{NAME}\n' | sort -u > /etc/infra/image-packages
account() {
	groupadd -r "$1"
	useradd -r -M -g "$1" -d "/home/$1" -s "$2" "$1"
}
case "$host" in
zero)
	account backup /bin/bash
	install -d -m 700 /root/.ssh
	install -m 600 fixture/root-ssh/{restore,known_hosts} /root/.ssh/
	install -m 644 fixture/root-ssh/restore.pub /root/.ssh/
	;;
three)
	account backup /usr/sbin/nologin
	account restore /bin/bash
	# Exercise the real modeless firmware guard even on a BIOS guest.
	if ! findmnt --fstab -n /boot/efi >/dev/null; then
		mkdir -p /boot/efi
		echo 'LABEL=SIMESP /boot/efi vfat defaults 0 0' >> /etc/fstab
	fi
	;;
esac
install -d -m 700 /root/sim
# Leap can ship vendor policy readable by others despite visudo requiring
# 0440 (bsc#1249447). Tighten only those image files in the writable guest
# snapshot. Keep the vendor include chain and any /etc overrides intact.
if ! visudo -c >/dev/null 2>&1; then
	echo 'Image failed visudo -c before vendor mode checks' > /root/sim/sudo-modes
	for file in /usr/etc/sudoers /usr/etc/sudoers.d/50-{wheel,sudo}-auth-self; do
		if [ ! -f "$file" ] || [ -L "$file" ]; then continue; fi
		meta=$(stat -c '%u:%g:%h:%a' "$file")
		printf 'image %s uid:gid:links:mode=%s\n' "$file" "$meta" >> /root/sim/sudo-modes
		case "$meta" in
		0:0:1:444|0:0:1:644) chmod 0440 "$file" ;;
		esac
	done
fi
cp -r fixture/{env,sidecars} /root/sim/
install -d -m 700 /root/volumes
cp -r fixture/volumes/. /root/volumes/
policy=$(sed -n 's/^SELINUXTYPE=//p' /etc/selinux/config)
setfiles -F "/etc/selinux/$policy/contexts/files/file_contexts" /home /usr/local /root
