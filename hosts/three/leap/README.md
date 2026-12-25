# `three` backup array

Unlock from the phone or laptop, in any directory:

```fish
# unlock three's array; sudo asks for gavin's password, then systemd for the passphrase
ssh -t three 'sudo systemctl start systemd-cryptsetup@WXB2D76N8PYJ.service; and sudo systemctl start media-backup.mount'
```

Lock from the phone or laptop, in any directory:

```fish
# lock three's array: Docker first, then the mount, then the LUKS volume; it prints
# "locked" only once the volume is really closed
ssh -t three 'sudo systemctl stop docker.service media-backup.mount systemd-cryptsetup@WXB2D76N8PYJ.service; and test ! -e /dev/mapper/WXB2D76N8PYJ; and echo locked'
```
