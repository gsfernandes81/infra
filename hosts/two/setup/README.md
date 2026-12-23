# `two` — host setup

Raspberry Pi 1 B+ · ARMv6 · 512 MB · Alpine · OpenRC.

`two` runs no deployment; it is kept for the lifeboat role in
[`docs/roadmap.md`](../../../docs/roadmap.md#5-two--keep-it-as-the-lifeboat).
Run every command as **root** unless a step says otherwise.

---

## 1. Packages

```sh
apk add --no-cache iptables git ca-certificates
```

## 2. zram swap

```sh
modprobe zram
echo lz4  > /sys/block/zram0/comp_algorithm
echo 256M > /sys/block/zram0/disksize
mkswap /dev/zram0
swapon -p 100 /dev/zram0

cat > /etc/sysctl.d/60-zram.conf <<'EOF'
vm.swappiness = 100
vm.page-cluster = 0
EOF
sysctl -p /etc/sysctl.d/60-zram.conf
```

Persist across reboots:

```sh
cat > /etc/local.d/zram.start <<'EOF'
#!/bin/sh
modprobe zram
echo lz4  > /sys/block/zram0/comp_algorithm
echo 256M > /sys/block/zram0/disksize
mkswap /dev/zram0
swapon -p 100 /dev/zram0
EOF
chmod +x /etc/local.d/zram.start
rc-update add local default
```

## 3. Protect cloudflared from the OOM killer

```sh
cat > /etc/local.d/oom.start <<'EOF'
#!/bin/sh
for d in /proc/[0-9]*; do
    [ "$(cat "$d/comm" 2>/dev/null)" = cloudflared ] && echo -1000 > "$d/oom_score_adj"
done
exit 0
EOF
chmod +x /etc/local.d/oom.start
rc-update add local default
/etc/local.d/oom.start
```

Do not use `pgrep -x cloudflared` — busybox `pgrep` matches the full `argv[0]` path, not `comm`, and finds nothing.

## 4. Firewall

The box needs the gateway and the internet. It does not need the rest of the LAN.

```sh
# egress
iptables -A OUTPUT -d 192.168.86.1     -j ACCEPT
iptables -A OUTPUT -d 10.89.0.0/16     -j ACCEPT
iptables -A OUTPUT -d 192.168.86.0/24  -j REJECT --reject-with icmp-host-unreachable
iptables -A OUTPUT -d 10.0.0.0/8       -j REJECT
iptables -A OUTPUT -d 172.16.0.0/12    -j REJECT

# ingress — access is via the cloudflare tunnel, which is outbound
iptables -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A INPUT -i lo -j ACCEPT
iptables -A INPUT -s 192.168.86.0/24 -j DROP

/etc/init.d/iptables save
rc-update add iptables default
```

## 5. Repo checkout

The checkout the plays use is `~gavin/infra`. As **gavin**:

```sh
git clone git@github.com:gsfernandes81/infra.git ~/infra
```

---

## Verify

| Command | Expect |
|---|---|
| `swapon --show` or `cat /proc/swaps` | `/dev/zram0` |
| `ping -c1 192.168.86.1` | replies |
| `ping -c1 192.168.86.103` | rejected |

---

## Recovery

| Symptom | Fix |
|---|---|
| No SSH after a reboot | Nothing starts at boot by design. If cloudflared is down, console or SD card only. |
