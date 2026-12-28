#!/bin/bash
# pass and fail always succeed, so `A && pass || fail` can never run both.
# shellcheck disable=SC2015
# Exercise first provisioning and DNS retries in a disposable controller home.
# The fixture omits one's config until the initial credential has been delivered.
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
port=8787
api="http://127.0.0.1:$port/client/v4"
work=$(mktemp -d) || exit 1
export HOME="$work/home"
creds=$work/one.json
private=$HOME/.config/infra
install -d -m 700 "$private" "$work/vault/hosts/one" "$work/hosts"
cp "$repo/vault/manifest.json" "$work/vault/"
cp -r "$repo/hosts/zero" "$repo/hosts/three" "$work/hosts/"
fails=0

pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*"; fails=$((fails + 1)); }
state() { curl -fsS "http://127.0.0.1:$port/__state"; }
control() { curl -fsS -X POST -H 'Content-Type: application/json' -d "$1" "http://127.0.0.1:$port/__control" >/dev/null; }
jq_state() { state | python3 -I -c "import json,sys; s=json.load(sys.stdin); print($1)"; }

python3 -I "$here/mock_api.py" "$port" &
mock_pid=$!
trap 'kill $mock_pid 2>/dev/null; rm -rf "$work"' EXIT
for _ in $(seq 1 20); do curl -fsS "http://127.0.0.1:$port/__state" >/dev/null 2>&1 && break; sleep 0.5; done
# Every adverse case below would pass on a stand-in that never started; refuse instead.
curl -fsS "http://127.0.0.1:$port/__state" >/dev/null || { echo "the stand-in did not start" >&2; exit 1; }

install -d -m 700 "$HOME/.config/cloudflare"
printf 'sim-token\n' > "$HOME/.config/cloudflare/api-token"
chmod 600 "$HOME/.config/cloudflare/api-token"

cp -r "$repo/ansible/group_vars" "$repo/ansible/host_vars" "$work/"
cat > "$work/inventory.sim" <<'INV'
[fleet]
# Omit one's tracked config to model initial provisioning.
one ansible_connection=local
# Never reached: the play must refuse each of these, which have a tracked tunnel config,
# zero and three under leap/system/, before any task touches it.
zero ansible_connection=local
three ansible_connection=local

[leap]
one
zero
three

[control]
localhost ansible_connection=local
INV

cd "$work" || exit 1
export ANSIBLE_CONFIG="$repo/ansible/ansible.cfg"
# leaks() searches a log for every secret this run knows: the token, each tunnel secret the
# stand-in received, and the credentials file as written and as slurp's base64 of it.
leaks() {
	local log=$1 secret
	grep -q 'sim-token' "$log" && fail "the API token appeared in $2"
	for secret in $(jq_state '" ".join(s["tunnel_secrets"].values())'); do
		grep -qF "$secret" "$log" && fail "a tunnel secret appeared in $2"
	done
	for file in "$private"/*/secret; do
		[ -f "$file" ] || continue
		grep -qF "$(cat "$file")" "$log" && fail "a recovery secret appeared in $2"
	done
	if test -f "$creds"; then
		grep -qF "$(base64 -w0 "$creds")" "$log" && fail "the credentials file, base64, appeared in $2"
	fi
	return 0
}
play() {
	ansible-playbook -i inventory.sim "$repo/ansible/playbooks/cloudflare/host-tunnel.yml" \
		-e "cf_api=$api control_checkout=$work cf_creds_path=$creds" -e '{"ansible_become":false}' --diff "$@" > play.log 2>&1
	local rc=$?
	leaks play.log "the play's output"

	return $rc
}
# Check full module results for leaks at -vv too.
play_verbose() {
	ansible-playbook -vv -i inventory.sim \
		"$repo/ansible/playbooks/cloudflare/host-tunnel.yml" -e "cf_api=$api control_checkout=$work cf_creds_path=$creds" -e '{"ansible_become":false}' --diff "$@" > play-verbose.log 2>&1
	local rc=$?
	leaks play-verbose.log "a -vv transcript"
	rm -f play-verbose.log
	return $rc
}
says() {
	python3 -I -c 'import sys; sys.exit(sys.argv[2] not in " ".join(open(sys.argv[1]).read().split()))' play.log "$1"
}

echo "== no target, a host not in the inventory, a group name, two hosts that have a tunnel"

if play; then fail "ran with no --limit"; else
	says 'Use --limit' && pass "refused without --limit, with its own message" || fail "no --limit failed, but not by its own check"
fi
if play --limit nonesuch; then fail "ran with an unknown target"; else
	says 'no hosts to target' && pass "refused an unknown target" || fail "an unknown target failed, but not by its own check"
fi
if play --limit fleet; then fail "ran with a group as the target"; else
	says 'Use --limit' && pass "refused a group as the target" || fail "a group target failed, but not by its own check"
fi
if play --limit zero; then fail "ran against zero, which has a tunnel"; else
	says 'already has a tunnel' && pass "refused zero, which has a tracked tunnel config" || fail "zero failed, but not by the existing-tunnel check"
fi
if play --limit three; then fail "ran against three, which has a tunnel"; else
	says 'hosts/three has a cloudflared-config.yml' && pass "refused three, whose tunnel config is under leap/system/" || fail "three failed, but not by the existing-tunnel check"
fi

echo "== a bad token"
printf 'not-the-token\n' > "$HOME/.config/cloudflare/api-token"
if play --limit one; then fail "ran with a rejected token"; else
	says 'will not accept this token' && pass "stopped on a rejected token, by the token check" || fail "a rejected token failed, but not by the token check"
fi
[ -e "$creds" ] && fail "wrote credentials with a rejected token" || pass "no credentials after a rejected token"
printf 'sim-token\n' > "$HOME/.config/cloudflare/api-token"

echo "== --check"
if play --limit one --check; then pass "dry run exits 0"; else fail "dry run failed"; fi
[ "$(jq_state 'len(s["tunnels"])')" = 0 ] && pass "dry run created no tunnel" || fail "dry run created a tunnel"
[ "$(jq_state 'len(s["records"])')" = 0 ] && pass "dry run wrote no DNS" || fail "dry run wrote DNS"
[ -e "$creds" ] && fail "dry run wrote credentials" || pass "dry run wrote no credentials"

echo "== no implicit creation; refuse a pre-existing Vault source"
new='{"new_tunnel":true}'
if play --limit one; then fail "minted without request"; else
	says 'Recover through Vault first' && pass "missing credentials require explicit creation" || fail "wrong missing-credential refusal"
fi
touch vault/hosts/one/tunnel.json.vault
if play --limit one -e "$new"; then fail "minted despite Vault source"; else
	says 'designated host Vault entry' && pass "refused existing Vault source" || fail "wrong Vault refusal"
fi
rm vault/hosts/one/tunnel.json.vault
[ -z "$(ls -A "$private")" ] || fail "created recovery material during preview or refusal"
[ "$(jq_state 'len(s["tunnels"])')" = 0 ] || fail "minted during refusal"

echo "== the real run"
if play_verbose --limit one -e "$new"; then pass "real run exits 0 (a -vv transcript, searched for secrets)"; else fail "real run failed"; fi
[ "$(jq_state 'len(s["tunnels"])')" = 1 ] && pass "one tunnel" || fail "tunnels: $(jq_state 'len(s["tunnels"])')"
tid=$(jq_state 'next(iter(s["tunnels"]), "")')
[ "$(jq_state 'next(iter(s["tunnels"].values()), {}).get("name")')" = one ] && pass "tunnel named one" || fail "tunnel name wrong"
rec=$(jq_state '[(r["name"], r["content"], r["proxied"]) for r in s["records"].values()]')
[ "$rec" = "[('ssh-one.gsrpi.uk', '$tid.cfargotunnel.com', True)]" ] && pass "CNAME ssh-one.gsrpi.uk -> the tunnel, proxied" || fail "records: $rec"
[ ! -e "$creds" ] || fail "creation wrote the host credential"
capture() {
	local dir
	for dir in "$private"/one-*; do
		[ -f "$dir/tunnel.json" ] || continue
		python3 -I - "$dir" "$1" <<'PYTHON' || continue
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
data = json.loads((path / 'tunnel.json').read_text())
if data['TunnelID'] != sys.argv[2]:
    sys.exit(1)
assert path.stat().st_mode & 0o777 == 0o700
assert all((path / name).stat().st_mode & 0o777 == 0o600 for name in ('secret', 'tunnel.json'))
assert data['TunnelSecret'] == (path / 'secret').read_text()
assert data['AccountTag'] == 'acct-sim'
PYTHON
		[ "$(cat "$dir/secret")" = "$(jq_state 's["tunnel_secrets"][next(iter(s["tunnels"]))]')" ] || return 1
		# Simulate separate explicit delivery; test-vault.py runs the real delivery play.
		install -m 600 "$dir/tunnel.json" "$creds" || return 1
		return 0
	done
	return 1
}
capture "$tid" && pass "private controller recovery matches the provider" || fail "invalid recovery files"
sum1=$(sha256sum "$creds" 2>/dev/null)

echo "== a re-run, then the same with a -vv transcript"
if play --limit one; then pass "re-run exits 0"; else fail "re-run failed"; fi
says "one's tunnel is $tid" && pass "printed the tunnel id" || fail "did not print the tunnel id"
if play_verbose --limit one; then pass "a -vv re-run exits 0, searched for secrets"; else fail "a -vv re-run failed"; fi
[ "$(jq_state 'len(s["tunnels"])')" = 1 ] && pass "re-run made no second tunnel" || fail "re-run made another tunnel"
[ "$(jq_state 'len(s["records"])')" = 1 ] && pass "re-run made no second record" || fail "re-run made another record"
[ "$(sha256sum "$creds" 2>/dev/null)" = "$sum1" ] && pass "re-run left the credentials as they were" || fail "re-run changed the credentials"

echo "== the CNAME pointed elsewhere, then a re-run"
control '{"repoint_records": true}'
if play --limit one; then pass "re-run exits 0"; else fail "re-run failed"; fi
[ "$(jq_state 'next(iter(s["records"].values()))["content"]')" = "$tid.cfargotunnel.com" ] && pass "re-run pointed the CNAME back" || fail "CNAME not repaired"
[ "$(jq_state 'len(s["records"])')" = 1 ] && pass "repaired in place, not duplicated" || fail "a second record was made"

echo "== the CNAME unproxied, then a re-run"
control '{"unproxy_records": true}'
if play --limit one; then pass "re-run exits 0"; else fail "re-run failed"; fi
[ "$(jq_state 'next(iter(s["records"].values()))["proxied"]')" = True ] && pass "re-run proxied the CNAME again" || fail "CNAME left unproxied"

echo "== the tunnel deleted at Cloudflare, then a re-run"
control '{"delete_tunnels": true}'
if play --limit one; then fail "ran on with credentials naming a dead tunnel"; else
	says 'which this account does not have' && pass "stopped on a dead tunnel, by its check" || fail "a dead tunnel failed, but not by its check"
fi
[ "$(jq_state 'len(s["tunnels"])')" = 1 ] && pass "made no replacement tunnel by itself" || fail "made a replacement tunnel"

echo "== a refused write, from a clean start"
control '{"reset": true}'
rm -f "$creds"
control '{"refuse_writes": true}'
if play --limit one -e "$new"; then fail "ran on through a refused write"; else pass "stopped on a refused write"; fi
says 'provider response withheld' && pass "provider refusal redacted" || fail "wrong provider refusal"
[ "$(find "$private" -name secret | wc -l)" = 2 ] || fail "refused provider request has no saved secret"
[ -e "$creds" ] && fail "wrote credentials for a tunnel that was refused" || pass "no credentials after a refused write"

echo "== a partial failure: the tunnel made, the DNS refused, then a re-run"
control '{"reset": true}'
rm -f "$creds"
control '{"refuse_dns": true}'
if play --limit one -e "$new"; then fail "ran on through a refused DNS write"; else
	says 'does not point at this tunnel' && pass "stopped on a refused DNS write, by its check" || fail "a refused DNS write failed, but not by its check"
fi
[ "$(jq_state 'len(s["tunnels"])')" = 1 ] && test ! -e "$creds" && capture "$(jq_state 'next(iter(s["tunnels"]), "")')" && pass "the tunnel and its private recovery JSON exist" || fail "the partial run did not leave a tunnel and credentials"
control '{"refuse_dns": false}'
if play --limit one; then pass "the re-run finished the job"; else fail "the re-run after a partial failure failed"; fi
[ "$(jq_state 'len(s["tunnels"])')" = 1 ] && [ "$(jq_state 'len(s["records"])')" = 1 ] && pass "one tunnel, one record after finishing" || fail "the re-run duplicated something"

echo "== the credentials lost after the tunnel was made, then a re-run"
rm -f "$creds"
if play --limit one; then fail "ran on with the name taken by its own lost tunnel"; else
	says 'Recover through Vault first' && pass 'refused to replace a lost credential' || fail 'wrong refusal after credential loss'
fi
[ "$(jq_state 'len(s["tunnels"])')" = 1 ] && pass "made no second tunnel" || fail "made a second tunnel"

echo "== a stale A record at the hostname, from a clean start"
control '{"reset": true}'
rm -f "$creds"
control '{"plant_a_record": "ssh-one.gsrpi.uk"}'
if play --limit one -e "$new"; then fail "ran on with an A record in the way"; else
	says 'record with that host already exists' && pass "stopped on an A record in the way, and printed Cloudflare's reason" || fail "an A record in the way failed, but not by its check"
fi

echo
echo "requests the stand-in saw:"
state | python3 -I -c 'import json,sys; [print("  ", r) for r in json.load(sys.stdin)["requests"]]' | sort | uniq -c
echo
if [ "$fails" -gt 0 ]; then echo "$fails check(s) FAILED"; exit 1; fi
echo "all checks passed"
