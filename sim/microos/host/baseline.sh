#!/bin/bash
# Disposable guest only. Never send validator output or policy contents to CI.
set -eu
if [ -f /root/sim/sudo-modes ]; then cat /root/sim/sudo-modes; fi
for file in /{usr/,}etc/sudoers /usr/etc/sudoers.d/50-{wheel,sudo}-auth-self \
	/etc/sudoers.d/{50-gavin,60-backup,60-restore}; do
	if [ -e "$file" ]; then stat -c 'live %n uid:gid:links:mode=%u:%g:%h:%a' "$file"; fi
done
timer=transactional-update.timer
systemctl show "$timer" -p LoadState -p ActiveState -p SubState -p Result
if ! validation=$(LC_ALL=C visudo -c 2>&1); then
	case "$validation" in
	*"bad permissions"*) reason=permissions ;;
	*"wrong owner"*) reason=ownership ;;
	*"unable to open"*) reason=open ;;
	*"syntax error"*) reason=syntax ;;
	*) reason=unknown ;;
	esac
	echo "FAIL full guest sudo policy (visudo -c): $reason"
	exit 1
fi
if [ "$(systemctl show "$timer" -p LoadState --value)" != masked ] ||
	[ "$(systemctl show "$timer" -p ActiveState --value)" != inactive ]; then
	echo "FAIL guest update timer must be masked and inactive"
	exit 1
fi
echo "PASS full guest sudo policy and inactive masked update timer"
