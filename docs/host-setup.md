# Building a host

Only `two` remains on Alpine; `one`, `three` and `zero` run openSUSE Leap 16.1 Immutable ([`docs/decisions.md`](decisions.md)).

`two`'s complete build is [`hosts/two/setup/README.md`](../hosts/two/setup/README.md): packages, zram, OOM protection, the firewall and the repo checkout. Its hardware is [`hosts/two/hardware.md`](../hosts/two/hardware.md) and its tracked `/etc` copies are described in [`hosts/two/system/README.md`](../hosts/two/system/README.md).

The old Alpine build notes for `zero` and `one` were retired with their Alpine cards on 2026-12-21; git history keeps them.
