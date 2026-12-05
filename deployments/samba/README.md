# samba

A trial SMB share on `three`, for a MacBook on `three`'s LAN. It may not stay: the last
section takes it down. Read this to set it up, to connect, or to remove it.

| file | what it holds |
|---|---|
| `compose.yaml` | smbd, the image pinned by tag and digest, on the host's network |
| `smb.conf` | the whole config: SMB3 at least, macOS's extensions, the LAN interfaces only |

The share is `samba`, the user `gavin`, and the files are gavin's (1000) on `three`. Its
data is the subvolume `/media/backup/samba` on the encrypted array, so the share is up
only while the array is unlocked, as Syncthing is. Only the first drive's btrfs is used.
When the second drive joins that filesystem, the subvolume comes along with everything
else, and nothing here changes.

**The LAN only.** smbd binds `127.0.0.1` and the interfaces named `en*`, `eth*` and `wl*`.
The firewall port it needs is open in firewalld's `public` zone, which also covers
`tailscale0`, because `tailscale0` is in no zone; smbd still does not listen there. The
deploy's probe checks that, since nothing else would show a wildcard bind.

## Setting it up

Three steps on `three`, after `ssh three`, with the array unlocked, then the deploy from the
phone.

1. **The subvolume.** The deploy refuses to start without it.

   ```fish
   # samba 1, on three: make the share's subvolume on the array, gavin's, and read it back
   sudo btrfs subvolume create /media/backup/samba; and sudo chown 1000:1000 /media/backup/samba; and sudo btrfs subvolume show /media/backup/samba | head -1; and ls -ld /media/backup/samba
   ```

   Good output: `Create subvolume '/media/backup/samba'`, then `samba` alone on a line, then
   a `drwxr-xr-x` line owned by `gavin`.

2. **The firewall**, port 445 in the `public` zone, now and after a reboot.

   ```fish
   # samba 2, on three: open SMB's port, now and after a reboot, and read the zone's ports back
   sudo firewall-cmd --permanent --add-port=445/tcp; and sudo firewall-cmd --reload; and sudo firewall-cmd --list-ports
   ```

   Good output: `success` twice, then `445/tcp`.

3. **The password**, which the Mac logs in with. fish asks for it and does not echo it, and
   it reaches `.env`, mode 600, by a builtin, so it is in no process list or history. A
   single quote in it would end the value early, so use none.

   ```fish
   # samba 3, on three: pull the repo, then write the share's password to .env at mode 600
   cd ~/infra; and git pull --ff-only; and cd deployments/samba; and read -s -P 'SMB password: ' p; and rm -f .env; and install -m 600 /dev/null .env; and printf "SMB_PASSWORD='%s'\n" $p >> .env; set -e p; ls -l .env
   ```

   Good output: one `-rw-------` line for `.env`.

4. **The deploy**, from the phone. The first command plans and changes nothing; the second
   asks before it starts anything.

   ```fish
   # samba 4, on the phone: plan the deploy, then deploy, which asks first
   cd ~/infra/ansible; and ansible-playbook playbooks/server-deploy-compose.yml -e deployment=samba --check -K
   ansible-playbook playbooks/server-deploy-compose.yml -e deployment=samba -K
   ```

   The plan names one container to create, `samba`, and one image to pull. After the `y`,
   the play waits for the healthcheck, then the probe reads the sockets on port 445. A
   failure names what smbd listens on; with no LAN address in it, `ip -br link` on `three`
   shows what the interfaces are called.

## Connecting from the Mac

`three`'s LAN address comes from DHCP. On `three`, `ip -4 -br addr` prints it. In Finder,
Go, Connect to Server, `smb://<address>/samba`, as `gavin` with the password from step 3.

`smbutil statshares -a` in the Mac's Terminal shows the version in use, `SMB_3.` and a
minor number. A Pi 4 has no AES instructions, so SMB3's signing costs CPU on `three`, and
throughput is lower than the network allows.

## Taking it down

Stop it first and the files last: a deleted directory leaves the container behind.

```fish
# samba down, on three: remove the container, close the port, and measure the subvolume
cd ~/infra/deployments/samba; and sudo docker compose down; and sudo firewall-cmd --permanent --remove-port=445/tcp; and sudo firewall-cmd --reload; and sudo btrfs filesystem du -s /media/backup/samba
```

Then, once the size is known and nothing in it is wanted,
`sudo btrfs subvolume delete /media/backup/samba`. In the repo: delete `deployments/samba/`,
`hosts/three/samba`, `ansible/deploy-hooks/samba/` and the rows that name samba in
`README.md` and `hosts/three/leap/README.md`, and mark the row in `docs/decisions.md`
⚠︎SUPERSEDED. `server-prune-images.yml` removes the image.
