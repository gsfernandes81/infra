#!/bin/bash
# Disposable guest only. Never send validator output or policy contents to CI.
set -eu
for file in /{usr/,}etc/sudoers /usr/etc/sudoers.d/50-{wheel,sudo}-auth-self \
	/etc/sudoers.d/{50-gavin,60-backup,60-restore}; do
	if [ -e "$file" ]; then stat -c 'live %n uid:gid:links:mode=%u:%g:%h:%a' "$file"; fi
done
timer=transactional-update.timer
systemctl show "$timer" -p LoadState -p ActiveState -p SubState -p Result
if ! python3 -I /root/sim/infra_sudoers.py; then
	echo "FAIL full guest sudo policy"
	exit 1
fi
if [ "$(systemctl show "$timer" -p LoadState --value)" != masked ] ||
	[ "$(systemctl show "$timer" -p ActiveState --value)" != inactive ]; then
	echo "FAIL guest update timer must be masked and inactive"
	exit 1
fi
echo "PASS full guest sudo policy and inactive masked update timer"
