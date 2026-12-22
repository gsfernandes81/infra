# Building a host

Only `two` remains on Alpine; `one`, `three` and `zero` run openSUSE Leap 16.1 Immutable ([`docs/decisions.md`](decisions.md)).

`two`'s complete build is [`hosts/two/setup/README.md`](../hosts/two/setup/README.md): packages, kernel modules, zram, the unprivileged deploy account, networking, the checkout and SSH. Its hardware is [`hosts/two/hardware.md`](../hosts/two/hardware.md) and its tracked `/etc` copies are described in [`hosts/two/system/README.md`](../hosts/two/system/README.md).

The old Alpine build notes for `zero` and `one` were retired with their Alpine cards on 2026-12-21; git history keeps them.
