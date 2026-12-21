#!/bin/bash
# Exercise fresh setup and a rerun offline, without GitHub or package downloads.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME=$tmp DEV_WORKSPACE=$tmp/workspace PATH=$tmp/bin:$PATH
mkdir -p "$DEV_WORKSPACE" "$tmp/bin" "$tmp/repos"
git config --global url."file://$tmp/repos/".insteadOf https://github.com/gsfernandes81/
for name in infra or3 destiny-director dossier nibbles ionic-traces claude-sessions bewitch zwana-quota opencode-notes; do
    git init -q --bare "$tmp/repos/$name.git"
    mkdir "$DEV_WORKSPACE/$name"
done
cat > "$tmp/bin/gh" <<'SH'
#!/bin/sh
printf '%s\n' infra or3 destiny-director dossier nibbles ionic-traces claude-sessions bewitch zwana-quota opencode-notes
SH
chmod +x "$tmp/bin/gh"
cat > "$tmp/bin/uv" <<'SH'
#!/bin/sh
echo "${PWD##*/} $*" >> "$HOME/syncs"
test "${PWD##*/}" != "${FAIL_REPO:-}"
SH
chmod +x "$tmp/bin/uv"
setup=$(dirname "$0")/../dev-setup
"$setup"
test "$(readlink "$DEV_WORKSPACE/or3/.env")" = "$HOME/.env.d/or3/.env"
test "$(readlink "$DEV_WORKSPACE/destiny-director/.env")" = "$HOME/.env.d/dd/.env"
test "$(wc -l < "$tmp/syncs")" = 5
grep -qx 'dossier sync --frozen --all-extras --group driver' "$tmp/syncs"
grep -qx 'ionic-traces sync --frozen --python 3.12' "$tmp/syncs"
rm "$DEV_WORKSPACE/or3/.env"
echo keep > "$DEV_WORKSPACE/or3/.env"
echo local > "$DEV_WORKSPACE/or3/unpublished"
if FAIL_REPO=dossier "$setup"; then exit 1; fi
test "$(wc -l < "$tmp/syncs")" = 10
grep -qx keep "$DEV_WORKSPACE/or3/.env"
grep -qx local "$DEV_WORKSPACE/or3/unpublished"
if "$setup" rollback-env or3/.env "$HOME/.env.d/.env"; then exit 1; fi
grep -qx keep "$DEV_WORKSPACE/or3/.env"
ln -sfnT "$HOME/.env.d/or3/.env" "$DEV_WORKSPACE/or3/.env"
"$setup" rollback-env or3/.env "$HOME/.env.d/.env"
test "$(readlink "$DEV_WORKSPACE/or3/.env")" = "$HOME/.env.d/.env"
"$setup" rollback-env or3/.env "$HOME/.env.d/.env"
test "$(readlink "$DEV_WORKSPACE/or3/.env")" = "$HOME/.env.d/.env"
if "$setup" rollback-env "$DEV_WORKSPACE/or3/.env" "$HOME/.env.d/or3/.env"; then exit 1; fi
test "$(readlink "$DEV_WORKSPACE/or3/.env")" = "$HOME/.env.d/.env"
if "$setup" rollback-env or3/.env .env.d/or3/.env; then exit 1; fi
test "$(readlink "$DEV_WORKSPACE/or3/.env")" = "$HOME/.env.d/.env"
ln -s old "$tmp/escape"
if "$setup" rollback-env ../escape "$HOME/.env.d/.env"; then exit 1; fi
test "$(readlink "$tmp/escape")" = old
