#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../ansible"
export HOME
HOME=$(mktemp -d)
port=8794
base=http://127.0.0.1:$port
python3 -I "$here/mock_api.py" "$port" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; rm -rf "$HOME"' EXIT
control() { curl -fsS -X POST -d "$1" "$base/__control" >/dev/null; }
state() { curl -fsS "$base/__state" > "$HOME/state"; }
for _ in {1..30}; do
    if state 2>/dev/null; then break; fi
    sleep 0.1
done
kill -0 "$pid"
mkdir -p "$HOME/.config/cloudflare"
echo sim-token > "$HOME/.config/cloudflare/api-token"
echo 'browser@example.org' > "$HOME/.config/cloudflare/access-emails"
chmod 600 "$HOME/.config/cloudflare/api-token"
cp ../dev/cloudflared.yml "$HOME/connector.yml"
token=$HOME/.config/cloudflare/opencode/opencode-remote.json
control '{"plant_tunnel":{"id":"11111111-1111-1111-1111-111111111111","name":"dev"},
          "plant_cname":{"name":"dev.gsrpi.uk","content":"11111111-1111-1111-1111-111111111111.cfargotunnel.com"}}'
play() {
    local result=0
    ansible-playbook playbooks/cloudflare/opencode-access.yml \
        -e "cf_api=$base/client/v4" -e "connector=$HOME/connector.yml" "$@" > "$HOME/log" 2>&1 || result=$?
    if grep -Eq 'sim-secret|sim-rotated|sim-token|browser@example.org' "$HOME/log"; then
        echo 'Credential leaked into Ansible output' >&2
        exit 1
    fi
    if ((result)); then tail -40 "$HOME/log"; return 1; fi
}
play --check
state
test ! -e "$token"
python3 -c 'import json,sys; s=json.load(open(sys.argv[1])); assert all(r.startswith("GET ") for r in s["requests"])' "$HOME/state"
control '{"refuse_access":true}'
if play > "$HOME/failure"; then exit 1; fi
grep -q 'No Access application' "$HOME/failure"
state
if grep -q 'opencode.gsrpi.uk' "$HOME/state"; then exit 1; fi
control '{"refuse_access":false}'
play
state
python3 - "$HOME/state" "$HOME/connector.yml" "$token" <<'PY'
import json, os, sys, yaml
state = json.load(open(sys.argv[1]))
token, = state['service_tokens']
assert token['name'] == 'opencode-remote' and token['duration'] == 'forever'
assert os.stat(sys.argv[3]).st_mode & 0o777 == 0o600
assert json.load(open(sys.argv[3])) == {'CF-Access-Client-Id': token['client_id'],
                                      'CF-Access-Client-Secret': 'sim-secret'}
app, = state['apps'].values()
policy, browser = app['policies']
assert policy['decision'] == 'non_identity'
assert policy['include'] == [{'service_token': {'token_id': token['id']}}]
assert browser['decision'] == 'allow' and browser['name'] == 'opencode-browser'
assert browser['include'] == [{'email': {'email': 'browser@example.org'}}]
assert app['session_duration'] == '24h'
ssh, or3, route, fallback = yaml.safe_load(open(sys.argv[2]))['ingress']
assert [ssh['service'], or3['service']] == ['ssh://127.0.0.1:2222', 'ssh://127.0.0.1:2223']
assert route['service'] == 'http://127.0.0.1:4096' and fallback == {'service':'http_status:404'}
assert route['hostname'] == app['domain'] == 'opencode.gsrpi.uk'
assert route['originRequest']['access'] == {'required': True, 'teamName': 'sim',
                                            'audTag': ['aud-' + app['id'][:8]]}
dev, remote = state['records'].values()
assert remote['name'] == app['domain'] and remote['proxied'] and remote['content'] == dev['content']
PY
control '{"drop_browser":true}'
play
state
python3 - "$HOME/state" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
app, = s['apps'].values()
assert sorted(p['decision'] for p in app['policies']) == ['allow', 'non_identity']
assert sum(r.startswith("POST ") and "/service_tokens" in r for r in s['requests']) == 1
PY
play
grep -q 'changed=0' "$HOME/log"
control '{"edit_app_policies":{"include":[{"everyone":{}}]}}'
play
state
python3 - "$HOME/state" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
app, = s['apps'].values()
assert app['policies'][0]['include'] == [{'service_token': {'token_id': s['service_tokens'][0]['id']}}]
assert app['policies'][1]['include'] == [{'email': {'email': 'browser@example.org'}}]
PY
control '{"edit_app_policies":{"decision":"bypass"}}'
if play > "$HOME/failure"; then exit 1; fi
grep -q 'Expected at most one' "$HOME/failure"
control '{"edit_app_policies":{"decision":"non_identity"},"drop_browser":true}'
rm "$token"
if play > "$HOME/failure"; then exit 1; fi
grep -q 'intentional replacement' "$HOME/failure"
play -e replace_token=true
grep -q sim-rotated "$token"
echo 'PASS: dry run, refusal, retry, both policies, upgrade, ingress, DNS, no-op, drift, bypass refusal and rotation'
