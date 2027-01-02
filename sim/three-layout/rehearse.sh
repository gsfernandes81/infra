#!/bin/bash
set -eu
./guest.sh init
./guest.sh pull /media/backup/immich 1
failed=0
check_restore() {
    ./guest.sh restore "$@" || failed=1
}
check_restore /media/backup/immich 1 original
./guest.sh split
./guest.sh labels
check_restore /media/immich-backup 1 policy
./guest.sh next
./guest.sh acl-control
check_restore /media/immich-backup 2 policy
./guest.sh labelled
check_restore /media/immich-backup 3 candidate
bash guest-units.sh
./guest.sh reverse
test "$failed" = 0
