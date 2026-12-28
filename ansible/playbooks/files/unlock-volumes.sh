# shellcheck shell=sh
# Finds, reads, unlocks and mounts the encrypted volumes a host keeps behind a typed
# passphrase. Run on that host by storage/unlock.yml, as `sh -c <this file>
# unlock-volumes <verb> ...`, as root for check, unlock and mount; never by hand, and never with a
# passphrase on its command line.
#
#   discover                                   one line per volume: mount, name, by a tab;
#                                              "+", mount, name for each further mount
#   read   <name> <mount> [<name> <mount>]...  one line per volume: name, need, reason
#   check                                      refuse unsafe storage before prompting
#   unlock <name>                              the passphrase on stdin, one line
#   mount  <mount> <name>...                   every volume open: mount, ask nothing
#
# THE VOLUMES ARE crypttab's, not a list kept beside it: every line marked `noauto` with no
# key file (`none`, `-` or nothing) waits for a typed passphrase, and nothing else does. A
# volume's mount is the fstab line ordered after its unit (`x-systemd.after=
# systemd-cryptsetup@<name>.service`), read from systemd's own unit rather than parsed
# here; one mount may name several volumes, the members of a btrfs RAID, and all of them
# are opened before it is mounted. A volume no mount names is `-`, and is unlocked only.
#
# `need`, in read's lines, is what the play does next: `open`, nothing (open, and its mount
# mounted); `mount`, no passphrase (open, mount not mounted); `ask`, the play asks (locked);
# `fail`, the reason says why it cannot. "Mounted" means mounted from any of the mount's
# volumes, since btrfs names one member in /proc/mounts. unlock and mount end with two
# lines, result=<word> and reason=<text>, and exit 0 whatever happened, so the play reads
# the outcome from them; neither line can hold the passphrase, which is never echoed, logged
# or written anywhere.
#
# ONE BRANCH PER INIT SYSTEM. systemd's is the only one so far. On another init discover
# lists crypttab's volumes with no mount, and read fails each, naming the init.
#
# ON SYSTEMD THE UNLOCK IS systemd's OWN. The play starts systemd-cryptsetup@<name>.service,
# as the manual unlock does, and answers the passphrase request that unit makes, through
# systemd-reply-password, which reads the passphrase on stdin. So every option in
# /etc/crypttab applies, and the unit is active afterwards: locking it again, the mount's
# dependants and the PartOf= on Docker behave exactly as after the owner's own unlock. With
# crypttab's default password cache, the
# second member of an array finds the passphrase the first was given and asks nothing; the
# play gives every member the same passphrase anyway, so a member that does ask is answered
# with it. A second request from the same process after the answer means the passphrase was
# wrong: it is cancelled, which fails the unit, and the failed state is reset so a later
# manual unlock starts clean. That reading needs a second try: a crypttab line with tries=1
# would fail the unit on a wrong passphrase without asking again, and the play would report
# a unit failure, not a wrong passphrase. A cached passphrase that fails uses a try too, with
# no request, so a cached volume needs tries=3 or more (crypttab's default) for the same
# reading. A volume something else opened between the read and the unlock reads as opened
# from the cache.
set -u

result() {
	printf 'result=%s\nreason=%s\n' "$1" "$2"
	exit 0
}

# Share the /etc lock with other unlock helpers, excluding infra_fstab_crypttab's
# writer until this shell closes fd 9. Only ENOENT means a clear marker.
storage_ready() {
	/usr/bin/python3 -I -c '
import fcntl, os, stat
try:
    fcntl.flock(9, fcntl.LOCK_SH | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit("Storage transaction in progress; retry after verification")
home = os.lstat("/root")
if os.geteuid() != 0 or home.st_uid != 0 or not stat.S_ISDIR(home.st_mode) or home.st_mode & 0o022:
    raise SystemExit("Cannot verify storage recovery directory")
try:
    os.lstat("/root/infra-storage.pending")
except FileNotFoundError:
    pass
else:
    raise SystemExit("Incomplete storage transaction; inspect offline")
' </dev/null || {
		[ "$verb" != check ] || exit 1
		result failed "storage busy, incomplete or unverifiable; inspect offline"
	}
}

init_system() {
	if [ -d /run/systemd/system ]; then
		echo systemd
	elif [ -d /run/openrc ]; then
		echo openrc
	else
		echo unknown
	fi
}

# The device mounted at $1, resolved to its /dev node, or nothing.
mounted_from() {
	src=$(awk -v m="$1" '$2 == m { s = $1 } END { print s }' /proc/self/mounts)
	[ -n "$src" ] && readlink -f "$src"
}

# ── systemd ──────────────────────────────────────────────────────────────────
crypt_unit() { systemd-escape --template=systemd-cryptsetup@.service "$1"; }
mount_unit() { systemd-escape -p --suffix=mount "$1"; }
state_of() { systemctl show -p ActiveState --value "$1"; }
# The names in unit $2's property $1, one per line, as the units are called. systemctl quotes
# a name that holds a backslash and doubles it ("systemd-cryptsetup@data\\x2d4.service"), which
# is every name with a dash in its escaped part, so no comparison with the real name matches
# until it is undone. A volume called data-4 was found by none of its mounts for that reason.
units_of() { systemctl show -p "$1" --value -- "$2" | tr ' ' '\n' | sed 's/^"//; s/"$//; s/\\\\/\\/g'; }
# Each unit $1 requires, with its state, on one line: which one failed, when a start fails
# for a dependency.
deps() {
	for d in $(units_of Requires "$1") $(units_of BindsTo "$1") $(units_of Requisite "$1"); do
		printf '%s=%s ' "$d" "$(state_of "$d")"
	done
}
# What the unit said since $2 (seconds since the epoch), on one line.
said() { journalctl -u "$1" --since "@$2" -o cat --no-pager 2> /dev/null | tail -n 3 | tr '\n' ' '; }

# crypttab's volumes that wait for a typed passphrase: noauto, and no key file.
passphrase_volumes() {
	[ -r /etc/crypttab ] || return 0
	awk '!/^[[:space:]]*(#|$)/ {
		key = (NF >= 3) ? $3 : "none"; opts = (NF >= 4) ? $4 : ""
		if ((key == "none" || key == "-") && ("," opts ",") ~ /,noauto,/) print $1
	}' /etc/crypttab
}

# Each volume and the fstab mount whose unit is ordered after the volume's, by a tab; "-"
# where no mount is. systemd has already read both files into units, so the mount units'
# After= is the link, and their unit names carry systemd's own escaping.
discover_systemd() {
	mounts=$(awk '!/^[[:space:]]*(#|$)/ && $3 != "swap" && $2 ~ /^\// { print $2 }' /etc/fstab)
	for name in $(passphrase_volumes); do
		unit=$(crypt_unit "$name") found=-
		for m in $mounts; do
			# --, since the root's unit is -.mount.
			case " $(units_of After "$(mount_unit "$m")" | tr '\n' ' ') " in
			*" $unit "*)
				if [ "$found" = - ]; then
					found=$m
				else
					# A second mount behind the same volume: named, not mounted.
					printf '+\t%s\t%s\n' "$m" "$name"
				fi
				;;
			esac
		done
		printf '%s\t%s\n' "$found" "$name"
	done
}

# Whether $1 is mounted from any of the volumes after it (/dev/mapper/<name>, resolved).
mounted_from_any() {
	at=$(mounted_from "$1")
	[ -n "$at" ] || return 1
	shift
	for n in "$@"; do
		[ "$at" = "$(readlink -f "/dev/mapper/$n" 2> /dev/null)" ] && return 0
	done
	return 1
}

# read_systemd <name> <mount> <every volume of that mount>...
read_systemd() {
	name=$1 mount=$2
	shift 2
	unit=$(crypt_unit "$name")
	at=
	[ "$mount" != - ] && at=$(mounted_from "$mount")
	if [ -e "/dev/mapper/$name" ]; then
		if [ "$mount" = - ]; then
			printf '%s\topen\topen; no fstab line names it\n' "$name"
		elif mounted_from_any "$mount" "$@"; then
			printf '%s\topen\topen, and %s mounted\n' "$name" "$mount"
		elif [ -n "$at" ]; then
			printf '%s\tfail\topen, but %s has %s mounted on it\n' "$name" "$mount" "$at"
		else
			printf '%s\tmount\topen, %s not mounted\n' "$name" "$mount"
		fi
		return
	fi
	if [ -n "$at" ]; then
		printf '%s\tfail\tlocked, but %s has %s mounted on it (mounted degraded?)\n' "$name" "$mount" "$at"
	elif [ "$(systemctl show -p LoadState --value "$unit")" != loaded ]; then
		printf '%s\tfail\tno %s: systemd has not read its crypttab line\n' "$name" "$unit"
	else
		# The unit is bound to its drive's device unit, which is active only while the drive
		# is there: asking for a passphrase for a drive that is not attached would only wait.
		for d in $(units_of BindsTo "$unit"); do
			case $d in
			*.device)
				if ! systemctl is-active --quiet "$d"; then
					printf '%s\tfail\tits drive is not attached (%s is inactive)\n' "$name" "$d"
					return
				fi
				;;
			esac
		done
		printf '%s\task\tlocked\n' "$name"
	fi
}

# Starts an open volume's LUKS unit, before its mount is started, as the manual unlock
# does. Starting the LUKS unit of an open volume asks for nothing, since systemd-cryptsetup
# finds the volume active and exits 0; it is started so the unit reads active, which the
# lock command stops. --no-block and a bounded wait, because a unit that did ask would wait
# for an answer with no timeout. The wait ends as soon as the unit is active, failed, or back
# to inactive after starting. NOTHING HERE STOPS THE LUKS UNIT: one that came up late would
# close a volume that is open, so a failure is only reset, and a unit still starting after
# 30 s is reported and left for the owner.
ensure_unit_active() {
	name=$1 since=$2
	unit=$(crypt_unit "$name")
	storage_ready
	systemctl start --no-block "$unit" || result failed "systemctl could not start $unit"
	i=0 started=no
	while :; do
		state=$(state_of "$unit")
		case $state in
		active) break ;;
		failed)
			why=$(said "$unit" "$since")
			storage_ready
			systemctl reset-failed "$unit" 2> /dev/null
			result failed "$unit failed on the open volume: ${why:-it said nothing}"
			;;
		inactive)
			if [ "$started" = yes ]; then
				result failed "$unit started and stopped again on the open volume: $(said "$unit" "$since")"
			fi
			;;
		*) started=yes ;;
		esac
		i=$((i + 1))
		if [ "$i" -gt 30 ]; then
			result failed "$unit is still $state after 30 s on the open volume, and is left as it is; check by hand: $(said "$unit" "$since")"
		fi
		sleep 1
	done
}

# mount_systemd <mount> <every volume of that mount>...
mount_systemd() {
	mount=$1 since=$(date +%s)
	shift
	munit=$(mount_unit "$mount")
	for n in "$@"; do
		[ -e "/dev/mapper/$n" ] || result failed "$n is not open, so $mount is not mounted"
		ensure_unit_active "$n" "$since"
	done
	storage_ready
	systemctl start "$munit" || result failed "$munit did not start: $(said "$munit" "$since") Its dependencies: $(deps "$munit")"
	mounted_from_any "$mount" "$@" ||
		result failed "$munit started, but $mount is not mounted from any of: $*"
}

unlock_systemd() {
	name=$1
	unit=$(crypt_unit "$name")
	reply=
	for r in /usr/lib/systemd/systemd-reply-password /lib/systemd/systemd-reply-password; do
		if [ -x "$r" ]; then
			reply=$r
			break
		fi
	done
	[ -n "$reply" ] || result failed "no systemd-reply-password on this host"
	pw=
	IFS= read -r pw || true
	[ -n "$pw" ] || result failed "no passphrase arrived"
	since=$(date +%s)
	storage_ready
	systemctl reset-failed "$unit" 2> /dev/null
	storage_ready
	systemctl start --no-block "$unit" || result failed "systemctl could not start $unit"
	# The request is a file in /run/systemd/ask-password whose PID= is the unit's own
	# process: systemd-cryptsetup asks for itself. Each file answered is remembered, so the
	# one being answered is not mistaken for a second request while it is still there.
	answered='' outcome='' deadline=$((since + 60))
	while [ "$(date +%s)" -lt "$deadline" ]; do
		state=$(state_of "$unit")
		if [ "$state" = active ]; then
			outcome=active
			break
		elif [ "$state" = failed ] || { [ "$state" = inactive ] && [ -n "$answered" ]; }; then
			outcome=failed
			break
		fi
		pid=$(systemctl show -p MainPID --value "$unit")
		for f in /run/systemd/ask-password/ask.*; do
			if [ ! -f "$f" ] || [ "$pid" = 0 ] || ! grep -qx "PID=$pid" "$f" 2> /dev/null; then
				continue
			fi
			case " $answered " in *" $f "*) continue ;; esac
			sock=$(sed -n 's/^Socket=//p' "$f")
			storage_ready
			if [ -z "$answered" ]; then
				# printf is the shell's own, so the passphrase is in no process's arguments.
				printf '%s\n' "$pw" | "$reply" 1 "$sock"
				pw=
				# The KDF runs once per try, and the next request, if any, waits for it.
				deadline=$(($(date +%s) + 120))
			else
				"$reply" 0 "$sock"
				outcome=wrong
			fi
			answered="$answered $f"
		done
		[ -n "$outcome" ] && break
		sleep 1
	done
	pw=
	case $outcome in
	active)
		if [ -z "$answered" ]; then
			result unlocked "unlocked with systemd's cached passphrase, asked nothing"
		fi
		result unlocked unlocked
		;;
	wrong)
		# The cancelled request fails the unit; wait for that, then clear it.
		i=0
		while [ "$(state_of "$unit")" = activating ] && [ "$i" -lt 30 ]; do
			i=$((i + 1))
			sleep 1
		done
		storage_ready
		systemctl reset-failed "$unit" 2> /dev/null
		if [ -e "/dev/mapper/$name" ]; then
			result failed "the passphrase was asked for again, yet /dev/mapper/$name exists; check by hand"
		fi
		result wrong "wrong passphrase; still locked"
		;;
	failed)
		why=$(said "$unit" "$since")
		storage_ready
		systemctl reset-failed "$unit" 2> /dev/null
		# With the cache on, a wrong answer is cached too, and the unit's last try reads it
		# back without asking, so it fails instead of making the second request: its journal
		# is what says the passphrase was wrong. Seen in the simulation, on a second volume
		# after the first was given a wrong passphrase.
		if [ -n "$answered" ] && journalctl -u "$unit" --since "@$since" -o cat --no-pager 2> /dev/null |
			grep -qiE 'passphrase incorrect|too many attempts'; then
			result wrong "wrong passphrase; still locked"
		fi
		result failed "$unit failed: ${why:-it said nothing}"
		;;
	*)
		if [ -z "$answered" ]; then
			# The start job would otherwise wait on, for a request nobody answers.
			storage_ready
			systemctl stop --no-block "$unit"
			asks=$(grep -h '^PID=\|^Id=' /run/systemd/ask-password/ask.* 2> /dev/null | tr '\n' ' ')
			result failed "$unit asked for no passphrase within 60 s (requests open: ${asks:-none}): $(said "$unit" "$since")"
		fi
		result failed "answered, but $unit is still $(state_of "$unit") after 120 s; check by hand"
		;;
	esac
}

# ── the verbs ────────────────────────────────────────────────────────────────
verb=${1:-}
[ $# -gt 0 ] && shift
init=$(init_system)
case $verb in
check|unlock|mount)
	exec 9</etc
	storage_ready
	;;
esac
case $verb in
check) ;;
discover)
	if [ "$init" = systemd ]; then
		discover_systemd
	else
		for name in $(passphrase_volumes); do printf -- '-\t%s\n' "$name"; done
	fi
	;;
read)
	# Each volume is read with every volume of its mount, from the whole list of pairs.
	pairs="$*"
	while [ $# -ge 2 ]; do
		if [ "$init" = systemd ]; then
			# shellcheck disable=SC2086  # names and mount points carry no spaces (the play checks)
			members=$(printf '%s\n' $pairs | awk -v m="$2" 'NR % 2 == 1 { n = $0 } NR % 2 == 0 && $0 == m { print n }')
			# shellcheck disable=SC2086
			read_systemd "$1" "$2" $members
		else
			printf '%s\tfail\tthis play unlocks on systemd only so far, and this host runs %s\n' "$1" "$init"
		fi
		shift 2
	done
	;;
unlock)
	[ $# -eq 1 ] || result failed "usage: unlock <name>"
	[ "$init" = systemd ] || result failed "this play unlocks on systemd only so far, and this host runs $init"
	unlock_systemd "$1"
	;;
mount)
	[ $# -ge 2 ] || result failed "usage: mount <mount> <name>..."
	[ "$init" = systemd ] || result failed "this play unlocks on systemd only so far, and this host runs $init"
	mount_systemd "$@"
	result mounted "$1 mounted"
	;;
*)
	echo "usage: discover | read <name> <mount>... | check | unlock <name> | mount <mount> <name>..." >&2
	exit 2
	;;
esac
