# shellcheck shell=bash
# shellcheck disable=SC2016  # the checks are shell code for sh -c, quoted on purpose
# one's own checks, appended to checks.sh by run-host.sh, so check and docker_checks are
# defined: Docker on its new store on the SSD, and the dev stack's group.

echo "-- Docker"
check "Docker runs, on the store on the SSD" sh -c '
	systemctl is-active docker && findmnt -no SOURCE /var/lib/docker | tee /dev/stderr | grep -q "/var-lib-docker-leap"'
docker_checks

echo "-- the dev stack's group"
check "devstack is gid 1001 and gavin is in it" sh -c '
	getent group devstack | tee /dev/stderr | grep -qE "^devstack:[^:]*:1001:(.*,)?gavin(,|$)"'
