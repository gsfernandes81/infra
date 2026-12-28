#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
git init -q
git config user.name 'Secret scan fixture'
git config user.email 'fixture@example.invalid'
git config core.hooksPath /dev/null
cp "$repo/.gitignore" .
printf 'PASSWORD=replace-me\n' > .env.example
git add .gitignore .env.example
"$repo/bin/check-secrets"
git commit -qm 'Clean example'
base=$(git rev-parse HEAD)

expect_rejected() {
    local expected=$1 message=$2 status=0 output
    shift 2
    output=$("$repo/bin/check-secrets" "$@" 2>&1) || status=$?
    if [[ $status != "$expected" || $output != *"$message"* ]]; then
        printf 'Expected %s (exit %s), got exit %s\n' "$message" "$expected" "$status" >&2
        return 1
    fi
    if [[ $output == *"$body"* ]]; then
        echo 'Scan output contained fixture contents' >&2
        return 1
    fi
}

printf -v body '%072d' 0
touch .env
git add -f .env
expect_rejected 1 'Tracked paths blocked by .gitignore:'
git commit -qm 'Force-added empty env file'
git rm -q .env
git commit -qm 'Remove env file'
expect_rejected 1 'Tracked paths blocked by .gitignore:' "$base..HEAD"
base=$(git rev-parse HEAD)

key_type='OPENSSH PRIVATE'
printf '%s\n' "-----BEGIN $key_type KEY-----" "$body" "-----END $key_type KEY-----" > config.txt
"$repo/bin/check-secrets"
git add config.txt
expect_rejected 3 'leaks found:'
git commit -qm 'Add synthetic key'
git rm -q config.txt
git commit -qm 'Remove synthetic key'
expect_rejected 3 'leaks found:' "$base..HEAD"

# Keyless structural fixture; sim/test-vault.py uses real ephemeral encryption.
file=vault/deployments/samba/env.vault
mkdir -p "${file%/*}"
printf '["deployments/samba/env.vault"]\n' > vault/manifest.json
python3 -c 'import textwrap
inner = b"\n".join([b"a"*64, b"b"*64, b"c"*32])
print("$ANSIBLE_VAULT;1.1;AES256")
print(textwrap.fill(inner.hex(), 80))' > "$file"
git add vault
"$repo/bin/check-secrets"
git commit -qm 'Well-formed vault envelope at a designated path'
base=$(git rev-parse HEAD)

printf 'PLAINTEXT=%s\n' "$body" > "$file"
git add "$file"
git restore --source=HEAD --worktree "$file"
expect_rejected 1 'invalid Vault'
git commit -qm 'Plaintext at a designated path'
git add "$file"
git commit -qm 'Restore envelope'
expect_rejected 1 'invalid Vault' "$base..HEAD"
