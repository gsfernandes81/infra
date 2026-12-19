#!/bin/bash
# Run as dev. SSH must work before the first GitHub or OpenRouter login.
set -euo pipefail
umask 077
cd "$HOME"
mkdir -p .config/opencode
for file in opencode.json permission-reviewer.jsonc; do
    ln -sfnT "/opt/dev/$file" ".config/opencode/$file"
done
git config --global user.name "$GIT_USER_NAME"
git config --global user.email "$GIT_USER_EMAIL"
git config --global credential.https://github.com.helper '!gh auth git-credential'

install -m 600 /etc/dev/ssh_config .ssh/config
install -m 600 /run/vessel-key .ssh/id_ed25519_or3ecr_m
rm -f .ssh/environment
env | grep -E '^(PATH|DOCKER_HOST|UV_LINK_MODE|UV_PYTHON_INSTALL_DIR|PLAYWRIGHT_BROWSERS_PATH|RAILWAY_NO_AUTO_UPDATE|RUSTUP_HOME|EDITOR|VISUAL|HELIX_RUNTIME)=' > .ssh/environment

listen() {
    local name=$1 port=$2 key=$3/ssh_host_ed25519_key
    test -s "/run/$name-keys"
    install -m 600 "/run/$name-keys" ".ssh/$name-keys"
    if [[ ! -f $key ]]; then
        ssh-keygen -q -t ed25519 -N '' -C "$name" -f "$key"
    fi
    /usr/sbin/sshd -D -e -f /etc/dev/sshd_config -p "$port" -h "$key" \
        -o "PidFile=$HOME/.ssh/$name.pid" -o "AuthorizedKeysFile=.ssh/$name-keys" &
}

# The CLI and the forwarded client use the same authenticated background service.
opencode service set hostname 127.0.0.1 >/dev/null
opencode service set port 4096 >/dev/null
listen dev 2222 "$HOME/.hub"
listen or3 2223 "$HOME/.ssh-host"
trap 'exit 0' TERM INT
if ! opencode service start >/dev/null; then
    echo 'OpenCode failed to start; ssh dev and check opencode service status' >&2
fi
wait -n
exit 1
