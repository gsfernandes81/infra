#!/bin/bash
# pass and fail always succeed, so `A && pass || fail` can never run both.
# shellcheck disable=SC2015
# Stub simulation for the isolated GitHub Actions runner plays. No root, no systemd,
# no Podman containers and no real GitHub: fakebin supplies useradd/mount/systemctl/
# systemd-run/podman stand-ins, mock_github.py answers the runner API, and two tiny
# HTTP-served fake runner tarballs stand in for the official releases. Runs both
# architectures (one aarch64 Leap, g14 x86-64 Arch WSL) and two example private repos
# through install, check mode, rerun, labels/identity, refused repos/platforms/
# checksum/isolation/limits, busy, update, disable/stop/start/enable, unregister,
# remove and explicit cache purge. Prints PASS or FAIL per check and exits 1 on any
# FAIL. CI runs it (.github/workflows/actions-runners-sim.yml).
#
# It writes only under a temporary directory plus ansible/inventory.actions-sim
# (removed on exit); nothing is registered anywhere.
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
checkout_before=$(git -C "$repo" status --porcelain --untracked-files=all)
work=$(mktemp -d "${RUNNER_TEMP:-/tmp}/actions-runners-sim.XXXXXX")
port_api=8791
port_dl=8792
api="http://127.0.0.1:$port_api"
dl="http://127.0.0.1:$port_dl"
admin_token="sim-admin-token-9f3a1c-secret-marker"
fails=0

pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*"; fails=$((fails + 1)); }
state() { curl -fsS "$api/__state"; }
control() { curl -fsS -X POST -H 'Content-Type: application/json' -d "$1" "$api/__control" >/dev/null; }
jq_state() { state | python3 -I -c "import json,sys; s=json.load(sys.stdin); print($1)"; }
fake_state() { python3 -I -c "import json,sys; s=json.load(open(sys.argv[1])); print($2)" "$1"; }

cleanup() {
	[ -n "${mock_pid-}" ] && kill "$mock_pid" 2>/dev/null
	[ -n "${dl_pid-}" ] && kill "$dl_pid" 2>/dev/null
	rm -f "$repo/ansible/inventory.actions-sim"
	rm -rf "$repo/bin/__pycache__" "$repo/sim/actions-runners/__pycache__" "$repo/ansible/callback_plugins/__pycache__"
	rm -rf "$work"
}
trap cleanup EXIT

mkdir -p "$work/serve/runner" "$work/sysroot-one" "$work/sysroot-g14"
python3 -I "$here/mock_github.py" "$port_api" &
mock_pid=$!
for _ in $(seq 1 20); do curl -fsS "$api/__state" >/dev/null 2>&1 && break; sleep 0.5; done
curl -fsS "$api/__state" >/dev/null || { echo "mock GitHub did not start" >&2; exit 1; }

# ── fake runner tarballs served over HTTP, at two versions ───────────────────
make_tar() { # <version> <arch> <dest>
	python3 -I - "$1" "$2" "$3" <<'PY'
import io, sys, tarfile
version, arch, dest = sys.argv[1:4]
with tarfile.open(dest, "w:gz") as tf:
    def add(path, data=b"stub\n", mode=0o644):
        ti = tarfile.TarInfo(path)
        ti.size = len(data)
        ti.mode = mode
        tf.addfile(ti, io.BytesIO(data))
    add("bin/Runner.Listener", b"#!/bin/sh\nexit 0\n", 0o755)
    add("externals/stub", b"stub\n")
    add("config.sh", b"#!/bin/sh\n", 0o755)
    add("env.sh", b"#!/bin/sh\n", 0o755)
    add("run.sh", b"#!/bin/sh\n", 0o755)
    add("run-helper.sh.template", b"#!/bin/sh\n", 0o755)
    add("VERSION", f"{version}-{arch}\n".encode())
PY
}
for ver in 2.339.1 2.339.2 2.339.3; do
	mkdir -p "$work/serve/runner/v$ver"
	for pair in "arm64:actions-runner-linux-arm64" "x64:actions-runner-linux-x64"; do
		arch=${pair%%:*}
		base=${pair#*:}
		file="$work/serve/runner/v$ver/$base-$ver.tar.gz"
		make_tar "$ver" "$arch" "$file"
	done
done
arm1=$(sha256sum "$work/serve/runner/v2.339.1/actions-runner-linux-arm64-2.339.1.tar.gz" | awk '{print $1}')
x641=$(sha256sum "$work/serve/runner/v2.339.1/actions-runner-linux-x64-2.339.1.tar.gz" | awk '{print $1}')
arm2=$(sha256sum "$work/serve/runner/v2.339.2/actions-runner-linux-arm64-2.339.2.tar.gz" | awk '{print $1}')
x642=$(sha256sum "$work/serve/runner/v2.339.2/actions-runner-linux-x64-2.339.2.tar.gz" | awk '{print $1}')
arm3=$(sha256sum "$work/serve/runner/v2.339.3/actions-runner-linux-arm64-2.339.3.tar.gz" | awk '{print $1}')
x643=$(sha256sum "$work/serve/runner/v2.339.3/actions-runner-linux-x64-2.339.3.tar.gz" | awk '{print $1}')
python3 -I -m http.server "$port_dl" --bind 127.0.0.1 --directory "$work/serve" >/dev/null 2>&1 &
dl_pid=$!
for _ in $(seq 1 20); do curl -fsS "$dl/runner/v2.339.1/actions-runner-linux-x64-2.339.1.tar.gz" >/dev/null 2>&1 && break; sleep 0.5; done
curl -fsS "$dl/runner/v2.339.1/actions-runner-linux-x64-2.339.1.tar.gz" >/dev/null || { echo "download server did not start" >&2; exit 1; }

# ── sysroots ────────────────────────────────────────────────────────────────
make_sysroot() { # <dir> <os-release-lines> <wsl:yes|no> <systemd:yes|no> <cgroup:yes|no> <userns:yes|no>
	local d=$1 osr=$2 wsl=$3 systemd=$4 cg=$5 userns=$6
	mkdir -p "$d/etc" "$d/proc/self" "$d/proc/sys/kernel" "$d/proc/sys/user" "$d/sys/fs/cgroup" "$d/run/systemd/system" "$d/etc"
	printf '%b\n' "$osr" > "$d/etc/os-release"
	printf '0::/init.scope\n' > "$d/proc/self/cgroup"
	local cpu siblings threads=4
	if [ "$wsl" = yes ]; then threads=16; fi
	for ((cpu=0; cpu<threads; cpu++)); do
		printf 'cpu%s 0 0 0 0\n' "$cpu" >> "$d/proc/stat"
		mkdir -p "$d/sys/devices/system/cpu/cpu$cpu/topology"
		siblings=$cpu
		if [ "$wsl" = yes ]; then siblings="$((cpu % 8)),$((cpu % 8 + 8))"; fi
		printf '%s\n' "$siblings" > "$d/sys/devices/system/cpu/cpu$cpu/topology/core_cpus_list"
	done
	if [ "$wsl" = yes ]; then
		printf 'MemTotal: 16777216 kB\n' > "$d/proc/meminfo"
		mkdir -p "$d/proc/sys/fs/binfmt_misc"
		: > "$d/proc/sys/fs/binfmt_misc/WSLInterop"
		printf 'Linux version 6.6.0-microsoft-standard-WSL2\n' > "$d/proc/version"
	else
		printf 'MemTotal: 1048576 kB\n' > "$d/proc/meminfo"
		printf 'Linux version 6.12.0-generic\n' > "$d/proc/version"
	fi
	if [ "$systemd" = no ]; then rm -rf "$d/run/systemd/system"; fi
	if [ "$cg" = yes ]; then
		printf 'cpuset cpu io memory hugetlb pids rdma\n' > "$d/sys/fs/cgroup/cgroup.controllers"
	else
		printf 'cpuset io pids\n' > "$d/sys/fs/cgroup/cgroup.controllers"
	fi
	if [ "$userns" = yes ]; then
		printf '1\n' > "$d/proc/sys/kernel/unprivileged_userns_clone"
		printf '10000\n' > "$d/proc/sys/user/max_user_namespaces"
	else
		printf '0\n' > "$d/proc/sys/kernel/unprivileged_userns_clone"
	fi
	: > "$d/etc/subuid"
	: > "$d/etc/subgid"
}
one_osr='ID="opensuse-leap"\nVERSION_ID="16.1"\nPRETTY_NAME="openSUSE Leap 16.1"'
g14_osr='ID=arch\nPRETTY_NAME="Arch Linux"'
make_sysroot "$work/sysroot-one" "$one_osr" no yes yes yes
make_sysroot "$work/sysroot-g14" "$g14_osr" yes yes yes yes
make_sysroot "$work/sysroot-nog14wsl" "$g14_osr" no yes yes yes
make_sysroot "$work/sysroot-nocgroup" "$one_osr" no yes no yes
make_sysroot "$work/sysroot-nouserns" "$one_osr" no yes yes no

if python3 -I - "$repo/bin/actions-runner" "$work/sysroot-one" <<'PY'
import runpy
import sys

runner = runpy.run_path(sys.argv[1])

def quota(percent, cpus, ceiling="auto"):
    return runner["runner_cpu_quota"]({"cpu_percent": percent, "cpu_quota": ceiling}, cpus)

assert quota(50, 1) == "50%"
assert quota("50", 3) == "150%"
assert quota(25, 16) == "400%"
assert quota(50, 16, "150%") == "150%"
assert quota(50, 4, "400%") == "200%"
for args in [(0, 4), (101, 4), ("50%", 4), (50, 4, "0%")]:
    try:
        quota(*args)
    except runner["Fail"]:
        continue
    raise AssertionError(args)

def budget(percent, per_core, ceiling="auto"):
    limits = {"memory_percent": percent, "memory_per_core_mb": per_core, "memory_max": ceiling}
    return runner["runner_memory_max"]({"limits": limits, "sysroot": sys.argv[2]}, 4)

assert budget("33", 512) == "337M"
assert budget(50, "64") == "256M"
assert budget(50, 512, "128M") == "128M"
assert budget(50, 512, "4G") == "512M"
for args in [(0, 512), (101, 512), (50, -1), (50, 0.5), (50, 512, "invalid")]:
    try:
        budget(*args)
    except runner["Fail"]:
        continue
    raise AssertionError(args)
PY
then pass "CPU and memory settings bound the shared slice and reject invalid values"
else fail "CPU and memory budget calculation"; fi

# ── fakebin ─────────────────────────────────────────────────────────────────
fakebin="$work/fakebin"
mkdir -p "$fakebin"
for cmd in getent useradd usermod userdel chown mkfs.ext4 mount umount mountpoint runuser systemctl systemd-run podman slirp4netns; do
	ln -s "$here/fakebin_dispatcher.py" "$fakebin/$cmd"
done
chmod +x "$here/fakebin_dispatcher.py"
fakebin_nopodman="$work/fakebin-nopodman"
mkdir -p "$fakebin_nopodman"
for cmd in getent useradd usermod userdel chown mkfs.ext4 mount umount mountpoint runuser systemctl systemd-run slirp4netns; do
	ln -s "$here/fakebin_dispatcher.py" "$fakebin_nopodman/$cmd"
done

# ── inventory and control-node configuration ───────────────────────────────
# The host play pulls its checkout from origin; give one its own clean clone seeded
# with this commit as main, so the simulation never pulls the real checkout.
one_checkout="$work/one-checkout"
git init -q --bare "$work/origin.git"
git -C "$repo" push -q "$work/origin.git" HEAD:refs/heads/main || { echo "could not seed origin" >&2; exit 1; }
git clone -q -b main "$work/origin.git" "$one_checkout" || { echo "could not clone one checkout" >&2; exit 1; }
one_behind="$work/one-behind"
git clone -q -b main "$work/origin.git" "$one_behind" || { echo "could not clone behind fixture" >&2; exit 1; }
git -C "$one_behind" reset -q --hard HEAD~1 || { echo "could not make behind fixture (need full history)" >&2; exit 1; }
cat > "$repo/ansible/inventory.actions-sim" <<INV
[fleet]
one ansible_connection=local infra_checkout=$one_checkout

[control]
localhost ansible_connection=local
INV
cat > "$work/repos.json" <<'JSON'
{"repositories": [{"id": 101, "full_name": "acme/private-a"}, {"id": 102, "full_name": "acme/private-b"}]}
JSON
printf '%s\n' "$admin_token" > "$work/token"
chmod 600 "$work/token"
chmod 700 "$work"
# also exercise the missing-config refusal later; normal config created above.

one_sim="$work/sim-one"; g14_sim="$work/sim-g14"
mkdir -p "$one_sim" "$g14_sim"
one_root="$work/one-root"; one_run="$work/one-run"; one_libexec="$work/one-libexec/bin"; one_systemd="$work/one-systemd"
g14_root="$work/g14-root"; g14_run="$work/g14-run"; g14_libexec="$work/g14-libexec/bin"; g14_systemd="$work/g14-systemd"

cd "$repo/ansible" || exit 1
export ANSIBLE_CONFIG="$repo/ansible/ansible.cfg"
common_args=(
	-e actions_runner_repos_file="$work/repos.json"
	-e actions_runner_admin_token_file="$work/token"
	-e actions_runner_api_url="$api"
	-e actions_runner_download_base="$dl/runner"
	-e actions_runner_base_image="docker.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c"
	-e actions_runner_cache_size_mb=8
	-e actions_runner_state_size_mb=4
	-e actions_runner_work_size_mb=16
	-e actions_runner_log_size_mb=4
	-e actions_runner_tasks_max=256
	-e actions_runner_stub=true
	-e actions_runner_become=false
)

leaks() {
	local log=$1
	grep -qF "$admin_token" "$log" && fail "the admin token appeared in $log"
	grep -q 'SIMTOKEN-' "$log" && fail "a short-lived token appeared in $log"
	grep -qF 'sim-runner-credential-marker' "$log" && fail "a runner credential appeared in $log"
	grep -q 'acme/private-' "$log" && fail "a private repository name appeared in $log"
	return 0
}

play_machine() { # <one|g14> <playbook> <logfile> <path-extra...> <-- ansible args...>
	local machine=$1 book=$2 logname=$3
	shift 3
	local extra=() envs=()
	if [ "$machine" = one ]; then
		extra=( -e actions_runner_root="$one_root" -e actions_runner_runtime_root="$one_run" -e actions_runner_libexec="$one_libexec" -e actions_runner_systemd_dir="$one_systemd" -e actions_runner_sysroot="$work/sysroot-one" -e actions_runner_arch_override=aarch64 )
		envs=( SIM_STATE_DIR="$one_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" SIM_SYSTEM_START_BIN="$repo/bin/actions-runner" SIM_RUNNER_ROOT="$one_root" SIM_RUNNER_RUNTIME_ROOT="$one_run" )
	else
		extra=( -e actions_runner_root="$g14_root" -e actions_runner_runtime_root="$g14_run" -e actions_runner_libexec="$g14_libexec" -e actions_runner_systemd_dir="$g14_systemd" -e actions_runner_sysroot="$work/sysroot-g14" -e actions_runner_arch_override=x86_64 )
		envs=( SIM_STATE_DIR="$g14_sim" SIM_SYSROOT="$work/sysroot-g14" SIM_MOCK_URL="$api" SIM_SYSTEM_START_BIN="$repo/bin/actions-runner" SIM_RUNNER_ROOT="$g14_root" SIM_RUNNER_RUNTIME_ROOT="$g14_run" )
	fi
	local log="$work/$logname"
	local run_path="$fakebin:$PATH"
	if [ -n "${SIM_BIN_OVERRIDE:-}" ]; then run_path="$SIM_BIN_OVERRIDE"; fi
	env "${envs[@]}" PATH="$run_path" ansible-playbook -i inventory.actions-sim "$book" \
		"${common_args[@]}" "${extra[@]}" -e actions_runner_version=2.339.1 \
		-e actions_runner_sha256_arm64="$arm1" -e actions_runner_sha256_x64="$x641" \
		"$@" > "$log" 2>&1
	local rc=$?
	leaks "$log"
	tail -n 18 "$log" | sed 's/^/    | /'
	return $rc
}
one() { play_machine one playbooks/server-actions-runners.yml one-play.log "$@"; }
g14() { play_machine g14 playbooks/client-laptop-actions-runner.yml g14-play.log "$@"; }
# same run through the default callback at -vv (catches a missing no_log on stdin/register)
play_machine_verbose() {
	local machine=$1 book=$2 logname=$3
	shift 3
	ANSIBLE_STDOUT_CALLBACK=default play_machine "$machine" "$book" "$logname" -vv "$@"
}
says() { # <logfile> <text>
	python3 -I -c 'import re,sys; print(re.sub(r"\s+", " ", open(sys.argv[1]).read().replace("↪", " ")))' "$1" | grep -qF -- "$2"
}
calls() { # <sim-dir> <command-name> <matching-substring> count
	grep -c "\"cmd\": \"$2\".*$3" "$1/commands.log" 2>/dev/null || true
}
var() { # <sim-dir> <python-expr over f>
	python3 -I -c "import json,sys; f=json.load(open(sys.argv[1]+'/fake.json')); print($2)" "$1"
}
runner_names() { jq_state "sorted(r['name'] for repo in s['repos'].values() for r in repo['runners'].values())"; }
repo_runner() { jq_state "json.dumps(s['repos']['$1']['runners'].get('$2', {}))"; }
token_requests() { jq_state 's["token_requests"]'; }
reg_writes() { jq_state 's["registration_writes"]'; }
rem_writes() { jq_state 's["removal_writes"]'; }

# ── 0. syntax checks ─────────────────────────────────────────────────────────
echo "== syntax checks"
python3 -m py_compile "$repo/bin/actions-runner" "$repo/bin/actions-runner-admin" "$here/mock_github.py" "$here/fakebin_dispatcher.py" \
	&& pass "python tools compile" || fail "python compile"
for book in playbooks/server-actions-runners.yml playbooks/client-laptop-actions-runner.yml; do
	if ansible-playbook --syntax-check -i inventory.actions-sim "$book" > "$work/syntax.log" 2>&1; then
		pass "syntax check $book"
	else
		fail "syntax check $book"; tail -n 20 "$work/syntax.log"
	fi
done

# ── 0b. static isolation posture and the container launch args ───────────────
echo "== isolation posture"
if grep -q '10.0.0.0/8' "$repo/ansible/playbooks/files/actions-runner/entrypoint.sh" \
	&& grep -q '172.16.0.0/12' "$repo/ansible/playbooks/files/actions-runner/entrypoint.sh" \
	&& grep -q '192.168.0.0/16' "$repo/ansible/playbooks/files/actions-runner/entrypoint.sh" \
	&& grep -q 'ct state established,related accept' "$repo/ansible/playbooks/files/actions-runner/entrypoint.sh" \
	&& grep -q 'policy drop' "$repo/ansible/playbooks/files/actions-runner/entrypoint.sh"; then
	pass "container entrypoint blocks private/local ranges and inbound, keeping established traffic"
else
	fail "entrypoint egress/inbound rules missing"
fi
iso_sim="$work/sim-iso"; mkdir -p "$iso_sim"
mkdir -p "$work/iso/runner" "$work/iso/work" "$work/iso/logs" "$work/iso/cache" "$work/iso/install/bin" "$work/iso/install/externals"
python3 -I - "$iso_sim/fake.json" "$work/iso/runner" "$work/iso/work" "$work/iso/logs" "$work/iso/cache" <<'PY'
import json, sys
path, *mounts = sys.argv[1:]
json.dump({
    "users": {}, "services": {}, "transient": {}, "properties": {}, "images": {},
    "mounts": {m: "/dev/fake" for m in mounts}, "next_uid": 300000,
}, open(path, "w"))
PY
SIM_STATE_DIR="$iso_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" \
	python3 "$repo/bin/actions-runner" instance-run --root "$work/iso" --repo-id 999 --user ghr999 \
	--paths-json "{\"inst_dir\":\"$work/iso\",\"config_dir\":\"$work/iso/config\",\"state_mp\":\"$work/iso/runner\",\"home_dir\":\"$work/iso\",\"runtime_dir\":\"$work/iso\",\"work_mp\":\"$work/iso/work\",\"log_mp\":\"$work/iso/logs\",\"cache_mp\":\"$work/iso/cache\",\"install_dir\":\"$work/iso/install\",\"image_tag\":\"infra-actions-runner-base:test\"}" \
	> "$work/iso.out" 2>&1
iso_argv=$(grep -E '"cmd": ".*podman"' "$iso_sim/commands.log" | tail -n 1)
if python3 -I -c '
import json, sys
a = json.loads(sys.argv[1])["argv"]
joined = " ".join(a)
checks = [
    "--read-only" in a,
    "--cap-drop=ALL" in a,
    "--cap-add=NET_ADMIN" in a,
    "--cap-add=SETPCAP" in a,
    "--security-opt" in a and "no-new-privileges" in a,
    "--network" in a and any("allow_host_loopback=false" in x for x in a),
    "--privileged" not in a,
    "-i" not in a,
    "docker.sock" not in joined and "podman.sock" not in joined,
    "/mnt/c" not in joined and "/home/gavin" not in joined,
    "destination=/runner/bin,ro" in joined,
    "destination=/runner" in joined,
    "destination=/runner/_work" in joined,
    "destination=/runner/_diag" in joined,
    "destination=/runner-cache" in joined,
    "RUNNER_CACHE_DIR=/runner-cache" in a,
]
raise SystemExit(0 if all(checks) else 1)
' "$iso_argv"; then
	pass "instance launch is read-only rootfs, no host network/socket, private mounts only"
else
	fail "instance launch isolation flags wrong"
fi

before_missing=$(grep -c '"cmd": ".*podman"' "$iso_sim/commands.log" || true)
python3 -I - "$iso_sim/fake.json" "$work/iso/cache" <<'PY'
import json, sys
path, cache = sys.argv[1:]
d = json.load(open(path))
d["mounts"].pop(cache, None)
json.dump(d, open(path, "w"))
PY
if SIM_STATE_DIR="$iso_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" \
	python3 "$repo/bin/actions-runner" instance-run --root "$work/iso" --repo-id 999 --user ghr999 \
	--paths-json "{\"inst_dir\":\"$work/iso\",\"config_dir\":\"$work/iso/config\",\"state_mp\":\"$work/iso/runner\",\"home_dir\":\"$work/iso\",\"runtime_dir\":\"$work/iso\",\"work_mp\":\"$work/iso/work\",\"log_mp\":\"$work/iso/logs\",\"cache_mp\":\"$work/iso/cache\",\"install_dir\":\"$work/iso/install\",\"image_tag\":\"infra-actions-runner-base:test\"}" \
	> "$work/iso-missing.out" 2>&1; then
	fail "instance-run launched with a missing backing mount"
else
	grep -q "backing mount" "$work/iso-missing.out" && pass "instance-run refused a missing backing mount" || fail "missing mount refusal not named"
fi
[ "$(grep -c '"cmd": ".*podman"' "$iso_sim/commands.log" || true)" = "$before_missing" ] && pass "refused launch did not invoke podman" || fail "refused launch invoked podman"

# ── 1. server play preflight refusals and check mode ─────────────────────────
echo "== boot/shutdown helper subcommands with two instances"
helper_root="$work/helper-root"; helper_sim="$work/sim-helper"; helper_runtime="$work/helper-runtime"
mkdir -p "$helper_root" "$helper_sim"
python3 -I - "$helper_root" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
state = {
    "version": 1, "platform": "one",
    "applied_limits": {"memory_max": "256M", "cpu_quota": "150%", "tasks_max": 256,
                       "cache_size_mb": 8, "state_size_mb": 4, "work_size_mb": 16, "log_size_mb": 4},
    "instances": {}, "caches": {},
}
for rid in ("201", "202"):
    d = root / "instances" / rid
    for sub in ("config", "home", "runner", "work", "logs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (root / "caches" / rid).mkdir(parents=True, exist_ok=True)
    (d / "config" / ".runner").write_text(json.dumps(
        {"agentName": f"compute-one-{rid}", "gitHubUrl": "https://github.com/acme/private-a",
         "workFolder": "/runner/_work"}))
    (d / "config" / ".credentials").write_text("{}")
    for name, size in (("state.img", 4), ("work.img", 16), ("logs.img", 4)):
        with open(d / name, "wb") as fh:
            fh.truncate(size * 1024 * 1024)
    cache_img = root / "caches" / (rid + ".img")
    with open(cache_img, "wb") as fh:
        fh.truncate(8 * 1024 * 1024)
    state["instances"][rid] = {
        "repo_id": rid, "runner_name": f"compute-one-{rid}", "labels": ["compute", "one"],
        "user": f"ghr{rid}", "enabled": True, "registered": True,
        "runner_version": "2.339.1", "runner_arch": "arm64", "arch_label": "ARM64",
        "cache_size_mb": 8, "state_size_mb": 4, "work_size_mb": 16, "log_size_mb": 4,
        "image_tag": "infra-actions-runner-base:test",
    }
    state["caches"][rid] = {"image": str(cache_img),
                            "mountpoint": str(root / "caches" / rid), "size_mb": 8}
(root / "state.json").write_text(json.dumps(state))
PY
helper_run() { env SIM_STATE_DIR="$helper_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" "$@"; }
rm -rf "$helper_runtime"
if helper_run python3 "$repo/bin/actions-runner" system-start --root "$helper_root" --runtime-root "$helper_runtime" > "$work/helper.log" 2>&1; then
	pass "system-start with empty runtime tree exits 0"
else
	fail "system-start failed"; tail -n 20 "$work/helper.log"
fi
[ -d "$helper_runtime/201" ] && [ "$(stat -c %a "$helper_runtime/201")" = 700 ] \
	&& [ -d "$helper_runtime/202" ] && [ "$(stat -c %a "$helper_runtime/202")" = 700 ] \
	&& pass "system-start recreated per-user XDG runtime dirs" || fail "runtime dirs not recreated"
[ "$(var "$helper_sim" 'sorted(k for k,v in f["transient"].items() if v.get("active"))')" = "['infra-actions-runner-201.service', 'infra-actions-runner-202.service']" ] \
	&& pass "system-start confirmed both instances active" || fail "transient units not active"
[ "$(var "$helper_sim" 'len(f["mounts"])')" = 8 ] && pass "system-start mounted all four images per instance" || fail "helper mounts: $(var "$helper_sim" 'f["mounts"]')"
if helper_run python3 "$repo/bin/actions-runner" system-stop --root "$helper_root" --runtime-root "$helper_runtime" > "$work/helper.log" 2>&1; then
	pass "system-stop with two instances exits 0"
else
	fail "system-stop failed"; tail -n 20 "$work/helper.log"
fi
[ "$(var "$helper_sim" 'len(f["mounts"])')" = 0 ] && [ "$(var "$helper_sim" 'sum(1 for v in f["transient"].values() if v.get("active"))')" = 0 ] \
	&& pass "system-stop stopped both units and unmounted images" || fail "system-stop incomplete"
# Successful start again, then a failed stop must refuse teardown before any unmount.
helper_run python3 "$repo/bin/actions-runner" system-start --root "$helper_root" --runtime-root "$helper_runtime" > "$work/helper.log" 2>&1
mounts_before=$(var "$helper_sim" 'len(f["mounts"])')
if env SIM_STATE_DIR="$helper_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" SIM_FAIL_STOP_UNITS=infra-actions-runner-202.service \
	python3 "$repo/bin/actions-runner" system-stop --root "$helper_root" --runtime-root "$helper_runtime" > "$work/helper.log" 2>&1; then
	fail "system-stop ignored a failed unit stop"
else
	says "$work/helper.log" "refusing teardown" && pass "failed stop refused teardown" || fail "failed stop not named"
fi
[ "$(var "$helper_sim" 'len(f["mounts"])')" = "$mounts_before" ] && pass "failed stop left every image mounted" || fail "failed stop unmounted something"
# Unknown unit state also refuses teardown before unmounting.
if env SIM_STATE_DIR="$helper_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" SIM_UNKNOWN_UNITS=infra-actions-runner-202.service \
	python3 "$repo/bin/actions-runner" system-stop --root "$helper_root" --runtime-root "$helper_runtime" > "$work/helper.log" 2>&1; then
	fail "system-stop accepted an unknown unit status"
else
	says "$work/helper.log" "unknown state" && pass "unknown unit status refused teardown" || fail "unknown status not named"
fi
[ "$(var "$helper_sim" 'len(f["mounts"])')" = "$mounts_before" ] && pass "unknown status left images mounted" || fail "unknown status unmounted something"
# Confirm failed startup (systemd-run submitted but unit inactive) fails the helper.
rm -rf "$helper_runtime" "$helper_sim/fake.json"
if env SIM_STATE_DIR="$helper_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" SIM_FAIL_START_UNITS=infra-actions-runner-202.service \
	python3 "$repo/bin/actions-runner" system-start --root "$helper_root" --runtime-root "$helper_runtime" > "$work/helper.log" 2>&1; then
	fail "system-start accepted an inactive unit"
else
	says "$work/helper.log" "did not become active" && pass "system-start refused an inactive unit" || fail "inactive startup not named"
fi

echo "== server refusals and check mode on one"
if one -e target=zero; then fail "server play ran for target=zero"; else
	says "$work/one-play.log" "server-actions-runners.yml runs on one only" && pass "refused target=zero" || fail "target=zero not refused by its check"
fi
if play_machine one playbooks/server-actions-runners.yml one-play.log -e actions_runner_arch_override=x86_64; then
	fail "server play accepted x86_64 on one"
else
	says "$work/one-play.log" "one is ARM64" && pass "refused wrong architecture on one" || fail "wrong arch not refused by its check"
fi
if play_machine one playbooks/server-actions-runners.yml one-play.log -e actions_runner_sysroot="$work/sysroot-nocgroup"; then
	fail "server play accepted missing cgroup controllers"
else
	says "$work/one-play.log" "cgroup v2 controllers missing" && pass "refused missing cgroup delegation/limits" || fail "missing cgroup not refused by its check"
fi
if play_machine one playbooks/server-actions-runners.yml one-play.log -e actions_runner_sysroot="$work/sysroot-nouserns"; then
	fail "server play accepted disabled userns"
else
	says "$work/one-play.log" "unprivileged user namespaces are disabled" && pass "refused missing user namespace isolation" || fail "userns not refused by its check"
fi
if play_machine one playbooks/server-actions-runners.yml one-play.log -e actions_runner_memory_max=; then
	fail "server play accepted empty memory limit"
else
	says "$work/one-play.log" "isolation limits incomplete" && pass "refused missing aggregate memory limit" || fail "missing limit not refused by its check"
fi
# The CI runner has a real podman, so a fakebin without podman alone would find
# it later on PATH. For this one case use a PATH containing only the fake commands
# and the few real commands the play itself needs; no real podman is reachable.
nopodman_bin="$work/nopodman-bin"
mkdir -p "$nopodman_bin"
for cmd in getent useradd usermod userdel chown mkfs.ext4 mount umount mountpoint runuser systemctl systemd-run slirp4netns; do
	ln -s "$here/fakebin_dispatcher.py" "$nopodman_bin/$cmd"
done
# Link real system tools for Ansible and the play, but never any podman/docker
# binary; fake names added above take precedence.
for dir in /usr/local/sbin /usr/local/bin /usr/sbin /usr/bin /sbin /bin; do
	[ -d "$dir" ] || continue
	for f in "$dir"/*; do
		[ -x "$f" ] || continue
		b=$(basename "$f")
		case "$b" in podman|podman-remote|podman-compose|docker|dockerd) continue ;; esac
		[ -e "$nopodman_bin/$b" ] || ln -s "$f" "$nopodman_bin/$b"
	done
done
for cmd in ansible-playbook python3 env git sh bash; do
	found=$(command -v "$cmd" 2>/dev/null || true)
	[ -n "$found" ] && [ ! -e "$nopodman_bin/$cmd" ] && ln -s "$found" "$nopodman_bin/$cmd"
done
if SIM_BIN_OVERRIDE="$nopodman_bin" play_machine one playbooks/server-actions-runners.yml one-play.log; then
	fail "server play ran without podman"
else
	says "$work/one-play.log" "missing sandbox prerequisites: podman" && pass "refused missing podman isolation prerequisite" || fail "missing podman not refused by its check"
fi
[ "$(token_requests)" = 0 ] && [ "$(reg_writes)" = 0 ] && [ ! -e "$one_root/state.json" ] && pass "refusals changed and registered nothing" || fail "refusals changed something"

if one --check; then pass "--check exits 0"; else fail "--check failed"; fi
[ "$(token_requests)" = 0 ] && pass "--check requested no registration/removal token" || fail "--check requested $(token_requests) tokens"
[ "$(reg_writes)" = 0 ] && [ "$(rem_writes)" = 0 ] && pass "--check registered/removed nothing" || fail "--check mutated remote"
[ ! -e "$one_root/state.json" ] && [ ! -e "$one_libexec" ] && pass "--check wrote no state or support files" || fail "--check wrote files"
says "$work/one-play.log" "register compute-one-101" && pass "--check reported the planned registration" || fail "--check did not report plan"

echo "== server check mode does not pull a behind checkout"
head_before=$(git -C "$one_behind" rev-parse HEAD)
tree_before=$(cd "$one_behind" && git ls-files -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')
if one --check -e infra_checkout="$one_behind"; then
	fail "server check accepted a behind checkout"
else
	says "$work/one-play.log" "never pulls or writes the checkout" \
		&& pass "refused behind checkout with guidance" || fail "behind checkout not refused by its check"
fi
[ "$(git -C "$one_behind" rev-parse HEAD)" = "$head_before" ] \
	&& [ "$(cd "$one_behind" && git ls-files -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')" = "$tree_before" ] \
	&& pass "behind checkout HEAD and contents stayed unchanged" || fail "check mode changed the checkout"
[ "$(git -C "$one_behind" rev-parse HEAD)" != "$(git -C "$one_checkout" rev-parse HEAD)" ] && pass "behind fixture is genuinely behind the review anchor" || fail "behind fixture is not behind"

echo "== failed cold self-test still accounts for its user and instance"
if (export SIM_FAIL_BUILD=1; one -e actions_runner_action=self-test); then
	fail "cold self-test succeeded despite failed sandbox build"
else
	says "$work/one-play.log" "simulated sandbox image build failure" \
		&& pass "failed cold self-test stopped at build" || fail "failed build not named"
fi
python3 -I - "$one_root/state.json" <<'PY' && pass "failed self-test recorded its instance before creating the user" || fail "failed self-test left unaccounted user"
import json, sys
s = json.load(open(sys.argv[1]))
i = s.get("instances", {}).get("101")
if not i or i.get("registered") is not False or i.get("enabled") is not False:
    raise SystemExit(1)
PY
[ "$(var "$one_sim" 'len(f["users"])')" -ge 1 ] && pass "failed self-test partial user is present for cleanup" || fail "failed self-test user missing"

echo "== owner-facing sandbox self-test with no token request"
tok=$(token_requests); regs=$(reg_writes)
if one -e actions_runner_action=self-test; then pass "self-test exits 0 before registration"; else fail "self-test failed"; fi
[ "$(token_requests)" = "$tok" ] && pass "self-test requested no short-lived token" || fail "self-test requested token"
[ "$(reg_writes)" = "$regs" ] && pass "self-test registered no runner" || fail "self-test registered runner"
selftest_line=$(grep -n '"selftest"' "$one_sim/commands.log" | tail -n 1 | cut -d: -f1 || true)
[ -n "$selftest_line" ] && pass "self-test launched the sandbox entrypoint" || fail "self-test container not run"
grep '"selftest"' "$one_sim/commands.log" | grep -q -- '"-i"' && fail "self-test unexpectedly attached stdin" || pass "self-test received no stdin token channel"
[ -f "$one_root/instances/101/state.img" ] && [ "$(( $(stat -c %s "$one_root/instances/101/state.img") / 1048576 ))" = 4 ] \
	&& [ "$(( $(stat -c %s "$one_root/instances/101/work.img") / 1048576 ))" = 16 ] \
	&& [ "$(( $(stat -c %s "$one_root/instances/101/logs.img") / 1048576 ))" = 4 ] \
	&& [ "$(( $(stat -c %s "$one_root/caches/101.img") / 1048576 ))" = 8 ] \
	&& pass "state/work/log/cache loop images have the configured sizes" || fail "loop image sizes wrong"
[ "$(var "$one_sim" 'len(f["users"])')" = 2 ] && pass "self-test created only the sandbox identities, no registration" || fail "self-test users: $(var "$one_sim" 'len(f["users"])')"
[ -e "$one_root/install/2.339.1-arm64/bin/Runner.Listener" ] \
	&& pass "cold self-test installed the verified runner release before launching" || fail "cold self-test did not prepare release"
python3 -I - "$one_root/state.json" <<'PY' && pass "self-test records cleanup-discoverable instances (unregistered, disabled)" || fail "self-test state not cleanup-discoverable"
import json, sys
s = json.load(open(sys.argv[1]))
inst = s.get("instances", {})
if sorted(inst) != ["101", "102"]:
    raise SystemExit(1)
if any(v.get("registered") or v.get("enabled") for v in inst.values()):
    raise SystemExit(1)
PY
# A standalone self-test must clean up through the normal lifecycle.
if one -e actions_runner_action=remove; then pass "self-test resources removable"; else fail "self-test removal failed"; fi
[ "$(var "$one_sim" 'len(f["users"])')" = 0 ] && [ "$(var "$one_sim" 'len(f["mounts"])')" = 0 ] \
	&& [ "$(python3 -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["instances"]))' "$one_root/state.json")" = 0 ] \
	&& pass "self-test removal cleaned users, mounts and instance records" || fail "self-test cleanup incomplete"
if one -e actions_runner_action=purge-cache; then pass "self-test cache purge exits 0"; else fail "self-test cache purge failed"; fi
[ "$(python3 -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["caches"]))' "$one_root/state.json")" = 0 ] \
	&& pass "self-test caches purged through normal lifecycle" || fail "self-test caches remained"

echo "== low space blocks allocation but not recovery operations"
state_before_low=$(sha256sum "$one_root/state.json" | awk '{print $1}')
tok=$(token_requests)
if one --check -e actions_runner_work_size_mb=99999999; then
	fail "install plan ignored insufficient free space"
else
	says "$work/one-play.log" "insufficient free storage" && pass "low free space refused new image allocation" || fail "low space not refused by allocation check"
fi
[ "$(token_requests)" = "$tok" ] && [ "$(sha256sum "$one_root/state.json" | awk '{print $1}')" = "$state_before_low" ] \
	&& pass "low-space refusal requested no token and wrote no state" || fail "low-space refusal mutated"
for op in status remove purge-cache; do
	if one -e actions_runner_action=$op -e actions_runner_work_size_mb=99999999; then
		pass "$op remains available with no free space for new images"
	else
		fail "$op failed under low-space image sizes"
	fi
done
[ "$(token_requests)" = "$tok" ] && pass "low-space recovery operations requested no token" || fail "low-space recovery requested token"

# ── 2. first install on one, verbose transcript, re-run ──────────────────────
echo "== first install on one (a -vv transcript is searched for secrets)"
if play_machine_verbose one playbooks/server-actions-runners.yml one-play-verbose.log; then
	pass "first install on one exits 0"
else
	fail "first install on one failed"
fi
leaks "$work/one-play-verbose.log"
[ "$(token_requests)" = 2 ] && pass "two registration tokens requested (one per repo)" || fail "token requests: $(token_requests)"
[ "$(reg_writes)" = 2 ] && pass "two repo-scoped runners registered" || fail "registration writes: $(reg_writes)"
[ "$(runner_names)" = "['compute-one-101', 'compute-one-102']" ] \
	&& pass "unique stable runner names per (repo, machine)" || fail "runner names: $(runner_names)"
labels_one=$(repo_runner acme/private-a compute-one-101 | python3 -I -c 'import json,sys; print(",".join(sorted(json.load(sys.stdin).get("labels", []))))')
[ "$labels_one" = "ARM64,Linux,compute,one,self-hosted" ] && pass "one runner carries default plus compute,one labels" || fail "one labels: $labels_one"
[ -e "$one_libexec" ] && [ -e "$one_systemd/infra-actions-runners.service" ] && [ -e "$one_systemd/actions-runners.slice" ] \
	&& pass "tracked support files installed" || fail "support files missing"
[ "$(var "$one_sim" 'f["properties"]["actions-runners.slice"]["MemoryMax"]')" = 512M ] \
	&& [ "$(var "$one_sim" 'f["properties"]["actions-runners.slice"]["CPUQuota"]')" = 200% ] \
	&& [ "$(var "$one_sim" 'f["properties"]["actions-runners.slice"]["TasksMax"]')" = 256 ] \
	&& pass "aggregate slice limits applied" || fail "slice limits not applied"
[ "$(var "$one_sim" 'len(f["users"])')" = 2 ] && pass "two dedicated unprivileged runner users created" || fail "users: $(var "$one_sim" 'len(f["users"])')"
[ "$(var "$one_sim" 'sorted(k for k,v in f["transient"].items() if v["slice"]=="actions-runners.slice")')" = "['infra-actions-runner-101.service', 'infra-actions-runner-102.service']" ] \
	&& pass "both instances launched as transient units in the shared slice" || fail "transient units missing"
[ "$(var "$one_sim" 'sum(1 for k in f["mounts"])')" = 8 ] && pass "state/work/log/cache images mounted per instance" || fail "mounts: $(var "$one_sim" 'f["mounts"]')"
grep '"cmd": ".*podman"' "$one_sim/commands.log" | grep '"config"' | grep -q '"run", "-i"' \
	&& pass "registration launch passes -i for stdin" || fail "registration launch lacks -i"
python3 -I - "$one_sim/commands.log" <<'PY' && pass "selftest ran before every registration in apply" || fail "selftest missing before registration"
import json, sys
ev = [json.loads(l) for l in open(sys.argv[1])]
modes = []
for e in ev:
    if not e["cmd"].endswith("podman"):
        continue
    a = e["argv"]
    if "run" not in a:
        continue
    for idx, x in enumerate(a):
        if x.startswith("infra-actions-runner-base:"):
            modes.append(a[idx + 1] if idx + 1 < len(a) else "")
            break
first_config = modes.index("config") if "config" in modes else -1
if first_config < 0 or "selftest" not in modes[:first_config]:
    raise SystemExit(1)
PY
python3 -I - "$one_sim/commands.log" <<'PY' && pass "instance launch mounts state/work/log/cache explicitly" || fail "nested mounts not explicit"
import json, sys
for line in open(sys.argv[1]):
    e = json.loads(line)
    if not e["cmd"].endswith("podman") or "run" not in e["argv"]:
        continue
    a = e["argv"]
    if "config" not in a:
        continue
    joined = " ".join(a)
    for dest in ("/runner", "/runner/_work", "/runner/_diag", "/runner-cache"):
        if f"destination={dest}" not in joined:
            raise SystemExit(1)
    if "--mount" not in a:
        raise SystemExit(1)
    break
PY
[ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["enabled"] and f["services"]["infra-actions-runners.service"]["active"]')" = True ] \
	&& pass "runner supervisor enabled and active" || fail "service not enabled/active"
[ "$(python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); print(len(s["instances"]), len(s["caches"]))' "$one_root/state.json")" = "2 2" ] \
	&& pass "state records two instances and two caches, with no secrets" || fail "bad state"
grep -qE 'sim-admin-token|SIMTOKEN|sim-runner-credential' "$one_root/state.json" && fail "state contains a secret marker" || pass "state has no secrets"
[ "$(test -f "$one_root/instances/101/config/.credentials" && stat -c '%a' "$one_root/instances/101/config/.credentials")" = 600 ] \
	&& pass "runner credential file is 0600 in the separate host config dir" || fail "credential mode wrong"
! grep -q 'acme/private' "$one_root/state.json" \
	&& pass "state holds no private repository names" || fail "private repository name persisted"
calls_before=$(calls "$one_sim" podman 'config')
systemd_before=$(calls "$one_sim" systemd-run '')
tok_before=$(token_requests)
echo "== unchanged re-run on one"
if one; then pass "unchanged re-run exits 0"; else fail "unchanged re-run failed"; fi
[ "$(token_requests)" = "$tok_before" ] && pass "unchanged re-run requested no token" || fail "re-run requested tokens"
[ "$(calls "$one_sim" podman 'config')" = "$calls_before" ] && [ "$(calls "$one_sim" systemd-run '')" = "$systemd_before" ] \
	&& pass "unchanged re-run registered and restarted nothing" || fail "unchanged re-run ran config/systemd-run"

echo "== self-test refuses active service, and start leaves active runner untouched"
selftest_before=$(grep -c '"selftest"' "$one_sim/commands.log" || true)
state_before_st=$(sha256sum "$one_root/state.json" | awk '{print $1}')
marker_before=$(sha256sum "$one_root/instances/101/config/.runner" | awk '{print $1}')
if one -e actions_runner_action=self-test; then
	fail "self-test ran while runner service active"
else
	says "$work/one-play.log" "refusing self-test while the runner service is active" \
		&& pass "self-test refused active service before writes" || fail "active self-test not refused by its check"
fi
[ "$(grep -c '"selftest"' "$one_sim/commands.log" || true)" = "$selftest_before" ] \
	&& [ "$(sha256sum "$one_root/state.json" | awk '{print $1}')" = "$state_before_st" ] \
	&& [ "$(sha256sum "$one_root/instances/101/config/.runner" | awk '{print $1}')" = "$marker_before" ] \
	&& pass "refused self-test wrote nothing" || fail "refused self-test mutated state/config"
# Stop only the second instance and unmount its images; leave 101 active and mark
# its job-side .runner to show start does not rewrite an active instance.
printf '%s\n' '{"agentName":"compute-one-101","marker":"active-untouched"}' > "$one_root/instances/101/runner/.runner"
python3 -I - "$one_sim/fake.json" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
if "infra-actions-runner-102.service" in d["transient"]:
    d["transient"]["infra-actions-runner-102.service"]["active"] = False
d["mounts"] = {k: v for k, v in d["mounts"].items() if "/instances/102/" not in k and "/caches/102" not in k}
json.dump(d, open(p, "w"))
PY
run101_before=$(grep -c 'unit=infra-actions-runner-101.service' "$one_sim/commands.log" || true)
if one -e actions_runner_action=start; then pass "start recovers stopped second while first active"; else fail "start with active first/stopped second failed"; fi
grep -q 'active-untouched' "$one_root/instances/101/runner/.runner" \
	&& pass "active runner state image was not replaced by start" || fail "start rewrote active runner config"
[ "$(grep -c 'unit=infra-actions-runner-101.service' "$one_sim/commands.log" || true)" = "$run101_before" ] \
	&& pass "start did not relaunch active first instance" || fail "start relaunched active first instance"
[ "$(var "$one_sim" 'f["transient"]["infra-actions-runner-102.service"]["active"]')" = True ] \
	&& [ "$(var "$one_sim" 'len(f["mounts"])')" = 8 ] && pass "start restored second instance and all mounts" || fail "start did not restore second"
cp "$one_root/instances/101/config/.runner" "$one_root/instances/101/runner/.runner"

# ── 3. laptop g14 refusals, check mode, install and re-run ───────────────────
echo "== g14 refusals"
if (export TERMUX_VERSION=0.118; play_machine g14 playbooks/client-laptop-actions-runner.yml g14-play.log); then
	fail "client play ran on Termux"
else
	says "$work/g14-play.log" "Termux is not a supported runner host" && pass "refused Termux" || fail "Termux not refused by its check"
fi
if play_machine g14 playbooks/client-laptop-actions-runner.yml g14-play.log -e actions_runner_arch_override=aarch64; then
	fail "g14 play accepted aarch64"
else
	says "$work/g14-play.log" "g14 is x86-64" && pass "refused wrong architecture on g14" || fail "g14 wrong arch not refused"
fi
if play_machine g14 playbooks/client-laptop-actions-runner.yml g14-play.log -e actions_runner_sysroot="$work/sysroot-nog14wsl"; then
	fail "g14 play accepted non-WSL"
else
	says "$work/g14-play.log" "must be WSL" && pass "refused non-WSL host" || fail "non-WSL not refused"
fi
[ "$(token_requests)" = 2 ] && [ "$(reg_writes)" = 2 ] && pass "g14 refusals mutated and registered nothing" || fail "g14 refusals changed remote state"
echo "== g14 --check, install, re-run"
tok_g=$(token_requests)
if g14 --check; then pass "g14 --check exits 0"; else fail "g14 --check failed"; fi
[ "$(token_requests)" = "$tok_g" ] && [ ! -e "$g14_root/state.json" ] && pass "g14 --check requested no token and wrote nothing" || fail "g14 --check mutated"
if g14; then pass "g14 first install exits 0"; else fail "g14 first install failed"; fi
[ "$(var "$g14_sim" 'f["properties"]["actions-runners.slice"]["MemoryMax"]')" = 4096M ] \
	&& [ "$(var "$g14_sim" 'f["properties"]["actions-runners.slice"]["CPUQuota"]')" = 800% ] \
	&& pass "eight WSL cores with sixteen threads share 4096 MiB and 800% CPU" || fail "wrong WSL slice limits"
[ "$(token_requests)" = 4 ] && pass "g14 requested two more registration tokens" || fail "tokens: $(token_requests)"
[ "$(reg_writes)" = 4 ] && pass "both machines serve both repos concurrently" || fail "reg writes: $(reg_writes)"
[ "$(runner_names)" = "['compute-g14-101', 'compute-g14-102', 'compute-one-101', 'compute-one-102']" ] \
	&& pass "one per (repository, machine), distinct across both machines" || fail "runner names: $(runner_names)"
labels_g14=$(repo_runner acme/private-b compute-g14-102 | python3 -I -c 'import json,sys; print(",".join(sorted(json.load(sys.stdin).get("labels", []))))')
[ "$labels_g14" = "Linux,X64,compute,g14,self-hosted" ] && pass "g14 runner carries X64 and compute,g14 labels" || fail "g14 labels: $labels_g14"
[ "$(var "$g14_sim" 'sum(1 for k,v in f["mounts"].items() if "g14-root" in k)')" = 8 ] && pass "g14 images mounted per instance" || fail "g14 mounts missing"
g14_calls=$(calls "$g14_sim" podman 'config'); g14_systemd_calls=$(calls "$g14_sim" systemd-run '')
if g14; then pass "g14 unchanged re-run exits 0"; else fail "g14 unchanged re-run failed"; fi
[ "$(token_requests)" = 4 ] && [ "$(calls "$g14_sim" podman 'config')" = "$g14_calls" ] && [ "$(calls "$g14_sim" systemd-run '')" = "$g14_systemd_calls" ] \
	&& pass "g14 unchanged re-run requested/registered/restarted nothing" || fail "g14 unchanged re-run mutated"

# ── 4. refused repositories ──────────────────────────────────────────────────
echo "== refused public, unlisted and id-mismatched repositories"
control '{"action":"set_repo","full_name":"acme/private-b","private":false,"visibility":"public"}'
if one --check; then fail "ran with a public repository"; else
	says "$work/one-play.log" "is not private" && pass "refused public repository" || fail "public repo not refused by visibility check"
fi
control '{"action":"set_repo","full_name":"acme/private-b","private":true,"visibility":"private"}'
cp "$work/repos.json" "$work/repos.good.json"
printf '%s\n' '{"repositories":[{"id":101,"full_name":"acme/private-a"},{"id":103,"full_name":"acme/unlisted"}]}' > "$work/repos.json"
if one --check; then fail "ran with an unlisted repository"; else
	says "$work/one-play.log" "not visible to the admin token" && pass "refused unlisted repository" || fail "unlisted repo not refused"
fi
cp "$work/repos.good.json" "$work/repos.json"
control '{"action":"set_repo","full_name":"acme/private-a","id":999}'
if one --check; then fail "ran with a mismatched repository id"; else
	says "$work/one-play.log" "repository id 101 does not match" && says "$work/one-play.log" "id 999;" &&
		pass "refused repository id mismatch" || fail "id mismatch not refused"
fi
control '{"action":"set_repo","full_name":"acme/private-a","id":101}'
[ "$(token_requests)" = 4 ] && [ "$(reg_writes)" = 4 ] && pass "repo refusals requested no token and changed nothing" || fail "repo refusals mutated"

# ── 5. labels, stale local/remote, interrupted registration ──────────────────
echo "== ambiguous labels and stale local/remote state"
control '{"action":"set_runner","repo":"acme/private-a","name":"compute-g14-101","labels":["self-hosted","Linux","X64","compute"]}'
if g14 --check; then fail "accepted a remote runner missing the g14 label"; else
	says "$work/g14-play.log" "has labels" && pass "refused mismatched remote labels" || fail "label mismatch not refused"
fi
control '{"action":"set_runner","repo":"acme/private-a","name":"compute-g14-101","labels":["self-hosted","Linux","X64","compute","g14"]}'
# stale local (valid local config, remote absent)
control '{"action":"delete_runner","repo":"acme/private-b","name":"compute-one-102"}'
tok=$(token_requests)
if one --check; then pass "--check exits 0 for a stale local registration"; else fail "--check failed on stale local registration"; fi
# check mode reports the repair but requests no token
[ "$(token_requests)" = "$tok" ] && pass "--check reported stale local repair without requesting a token" || fail "--check requested a token"
says "$work/one-play.log" "stale local registration (remote absent) will be repaired" && pass "--check named the stale-local repair" || fail "--check did not name stale-local repair"
if one; then pass "install repaired stale local registration"; else fail "stale local repair failed"; fi
[ "$(token_requests)" = "$((tok + 1))" ] && pass "stale local repair requested exactly one registration token" || fail "repair tokens: $(token_requests)"
[ "$(repo_runner acme/private-b compute-one-102 | python3 -I -c 'import json,sys; print(bool(json.load(sys.stdin)))')" = True ] \
	&& pass "stale local repair re-registered the runner" || fail "runner not re-registered"
# partial local (config incomplete, remote absent)
control '{"action":"delete_runner","repo":"acme/private-b","name":"compute-one-102"}'
rm -f "$one_root/instances/102/config/.runner" "$one_root/instances/102/config/.credentials"
: > "$one_root/instances/102/config/.credentials"
tok=$(token_requests)
if one; then pass "install repaired partial local registration"; else fail "partial local repair failed"; fi
[ "$(token_requests)" = "$((tok + 1))" ] && pass "partial local repair requested one token" || fail "partial repair tokens"
# partial local while remote still exists -> refusal
cp "$one_root/instances/102/config/.runner" "$work/runner102.saved"
rm "$one_root/instances/102/config/.runner"
tok=$(token_requests)
if one; then fail "accepted partial local with a remote runner"; else
	says "$work/one-play.log" "partial local registration and a remote runner" && pass "refused interrupted registration with ambiguous remote state" || fail "ambiguous partial not refused by its check"
fi
[ "$(token_requests)" = "$tok" ] && pass "ambiguous partial requested no token" || fail "ambiguous partial requested token"
cp "$work/runner102.saved" "$one_root/instances/102/config/.runner"
# remote exists, no local registration at all
cp "$one_root/instances/102/config/.runner" "$work/runner102.saved"
cp "$one_root/instances/102/config/.credentials" "$work/cred102.saved"
rm -f "$one_root/instances/102/config/.runner" "$one_root/instances/102/config/.credentials"
if one; then fail "replaced a remote-only runner blindly"; else
	says "$work/one-play.log" "exists but this host has no local registration" && pass "refused stale remote with no local state" || fail "remote-only not refused"
fi
cp "$work/runner102.saved" "$one_root/instances/102/config/.runner"
cp "$work/cred102.saved" "$one_root/instances/102/config/.credentials"

# ── 6. busy host and refused update ──────────────────────────────────────────
echo "== busy host refusals and status"
control '{"action":"set_runner","repo":"acme/private-a","name":"compute-one-101","busy":true,"status":"online"}'
if one -e actions_runner_action=disable; then fail "stopped a busy runner"; else
	says "$work/one-play.log" "refusing to stop/disable while runner(s) busy" && pass "refused to stop/disable busy runner" || fail "busy stop not refused"
fi
[ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["active"]')" = True ] && pass "busy refusal left service running" || fail "busy refusal stopped service"
if play_machine one playbooks/server-actions-runners.yml one-play.log -e actions_runner_action=update -e actions_runner_version=2.339.2 -e actions_runner_sha256_arm64="$arm2" -e actions_runner_sha256_x64="$x642"; then
	fail "updated a busy runner"
else
	says "$work/one-play.log" "is busy; refusing to stop/update" && pass "refused update while busy" || fail "busy update not refused"
fi
[ ! -e "$one_root/install/2.339.2-aarch64" ] && pass "busy update downloaded nothing" || fail "busy update downloaded release"
control '{"action":"set_runner","repo":"acme/private-a","name":"compute-one-101","busy":false,"status":"offline"}'
tok=$(token_requests)
if one -e actions_runner_action=status; then pass "status exits 0"; else fail "status failed"; fi
says "$work/one-play.log" "offline/idle" && pass "status reports offline host" || fail "status did not show offline"
says "$work/one-play.log" "repo id 101" && says "$work/one-play.log" "cache=" && pass "status inspects instances and caches" || fail "status summary incomplete"
[ "$(token_requests)" = "$tok" ] && pass "status requested no token" || fail "status requested a token"
control '{"action":"set_runner","repo":"acme/private-a","name":"compute-one-101","busy":false,"status":"online"}'

# ── 7. update, unchanged update, failed checksum ─────────────────────────────
echo "== pinned drift is refused on start and reboot keeps the installed release"
if one -e actions_runner_action=stop; then pass "stop at v1 exits 0"; else fail "stop at v1 failed"; fi
if one -e actions_runner_action=start -e actions_runner_version=2.339.2 \
	-e actions_runner_sha256_arm64="$arm2" -e actions_runner_sha256_x64="$x642"; then
	fail "start accepted requested pin drift from installed v1"
else
	says "$work/one-play.log" "differs from requested pin" && pass "start refused release-pin drift and pointed to update" || fail "drift refusal not named"
fi
[ "$(python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); print(all(i["runner_version"]=="2.339.1" for i in s["instances"].values()))' "$one_root/state.json")" = True ] \
	&& pass "refused drift left installed version recorded as v1" || fail "drift changed recorded version"
[ ! -e "$one_root/install/2.339.2-arm64" ] && pass "refused drift allocated no v2 release" || fail "drift extracted v2"
rm -rf "$one_run"
if env SIM_STATE_DIR="$one_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" \
	python3 "$repo/bin/actions-runner" system-start --root "$one_root" --runtime-root "$one_run" > "$work/helper.log" 2>&1; then
	pass "offline reboot helper starts the installed v1 release"
else
	fail "offline reboot helper failed after drift refusal"
fi
[ "$(var "$one_sim" 'sorted(k for k,v in f["transient"].items() if v.get("active"))')" = "['infra-actions-runner-101.service', 'infra-actions-runner-102.service']" ] \
	&& [ "$(python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); print(all(i["runner_version"]=="2.339.1" for i in s["instances"].values()))' "$one_root/state.json")" = True ] \
	&& pass "reboot launched v1 with state still naming v1" || fail "reboot/state version mismatch"
if one -e actions_runner_action=update -e actions_runner_version=2.339.2 -e actions_runner_sha256_arm64="$arm2" -e actions_runner_sha256_x64="$x642"; then
	pass "explicit update after drift exits 0"
else
	fail "update after drift failed"
fi
# Reset to v1 for the existing failed-update regression below.
if one -e actions_runner_action=update -e actions_runner_version=2.339.1 \
	-e actions_runner_sha256_arm64="$arm1" -e actions_runner_sha256_x64="$x641"; then
	pass "update back to v1 exits 0"
else
	fail "update back to v1 failed"
fi
echo "== update failure does not record the failed instance as updated"
tok=$(token_requests); regs=$(reg_writes)
if (export SIM_FAIL_START_UNITS=infra-actions-runner-102.service; \
	one -e actions_runner_action=update -e actions_runner_version=2.339.2 \
	-e actions_runner_sha256_arm64="$arm2" -e actions_runner_sha256_x64="$x642"); then
	fail "update accepted an inactive second instance"
else
	says "$work/one-play.log" "did not become active" && pass "update failed on inactive second instance" || fail "failed update not named"
fi
read ver101 ver102 <<<"$(python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); print(s["instances"]["101"]["runner_version"], s["instances"]["102"]["runner_version"])' "$one_root/state.json")"
[ "$ver101" = 2.339.2 ] && [ "$ver102" = 2.339.1 ] \
	&& pass "only confirmed update (101) recorded as applied; failed 102 stayed old" || fail "state after failed update: 101=$ver101 102=$ver102"
[ "$(runner_names)" = "['compute-g14-101', 'compute-g14-102', 'compute-one-101', 'compute-one-102']" ] \
	&& pass "failed update left both registrations intact" || fail "failed update changed remote state: $(runner_names)"
echo "== update to 2.339.2 on the remaining instance, unchanged update, failed checksum"
if one -e actions_runner_action=update -e actions_runner_version=2.339.2 -e actions_runner_sha256_arm64="$arm2" -e actions_runner_sha256_x64="$x642"; then
	pass "update to 2.339.2 exits 0"
else
	fail "update to 2.339.2 failed"
fi
[ -e "$one_root/install/2.339.2-arm64/bin/Runner.Listener" ] && pass "new release extracted" || fail "new release not extracted"
[ "$(python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); print(all(i["runner_version"]=="2.339.2" for i in s["instances"].values()))' "$one_root/state.json")" = True ] \
	&& pass "state records the updated version" || fail "state version not updated"
[ "$(token_requests)" = "$tok" ] && pass "update requested no registration token" || fail "update requested token"
says "$work/one-play.log" "start runner instance" && pass "update restarted the remaining idle instance" || fail "update did not restart"
tok2=$(token_requests)
if one -e actions_runner_action=update -e actions_runner_version=2.339.2 -e actions_runner_sha256_arm64="$arm2" -e actions_runner_sha256_x64="$x642"; then
	pass "unchanged update exits 0"
else
	fail "unchanged update failed"
fi
[ "$(token_requests)" = "$tok2" ] && pass "unchanged update requested no token" || fail "unchanged update requested token"
says "$work/one-play.log" "already at the pinned version and image" && pass "unchanged update says nothing to do" || fail "unchanged update did not report converged"
echo "== failed checksum changes nothing"
state_before_sha=$(sha256sum "$one_root/state.json" | awk '{print $1}')
tok=$(token_requests)
if one -e actions_runner_action=update -e actions_runner_version=2.339.3 \
	-e actions_runner_sha256_arm64=0000000000000000000000000000000000000000000000000000000000000000 \
	-e actions_runner_sha256_x64="$x643"; then
	fail "update accepted a bad checksum"
else
	says "$work/one-play.log" "runner release checksum mismatch" && pass "checksum mismatch stopped the update" || fail "checksum mismatch not named"
fi
[ ! -e "$one_root/install/2.339.3-aarch64" ] && pass "bad checksum extracted nothing" || fail "bad checksum extracted files"
[ "$(sha256sum "$one_root/state.json" | awk '{print $1}')" = "$state_before_sha" ] && pass "bad checksum left state untouched" || fail "bad checksum changed state"
[ "$(token_requests)" = "$tok" ] && pass "bad checksum requested no token" || fail "bad checksum requested token"
# Return lifecycle tests to the v1 pin they pass in common_args.
if one -e actions_runner_action=update -e actions_runner_version=2.339.1 \
	-e actions_runner_sha256_arm64="$arm1" -e actions_runner_sha256_x64="$x641"; then
	pass "update back to v1 exits 0 for lifecycle checks"
else
	fail "update back to v1 for lifecycle checks failed"
fi

# ── 8. stop/disable/start/enable ─────────────────────────────────────────────
echo "== disable, start, stop, enable"
child_stops_before=$(grep -c '"argv": \["stop", "infra-actions-runner-' "$one_sim/commands.log" || true)
if one -e actions_runner_action=disable; then pass "disable exits 0"; else fail "disable failed"; fi
[ "$(grep -c '"argv": \["stop", "infra-actions-runner-' "$one_sim/commands.log" || true)" = "$child_stops_before" ] \
	&& pass "disable let supervisor ExecStop own child shutdown (no duplicate stops)" || fail "disable stopped children again after supervisor"
[ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["enabled"]')" = False ] \
	&& [ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["active"]')" = False ] \
	&& pass "disable stopped and disabled supervisor" || fail "disable state wrong"
[ "$(var "$one_sim" 'sum(1 for v in f["transient"].values() if v.get("active"))')" = 0 ] && pass "disable stopped transient instances" || fail "transient instances still active"
[ "$(var "$one_sim" 'len(f["mounts"])')" = 0 ] && pass "disable unmounted images" || fail "mounts left after disable"
[ "$(reg_writes)" = "$regs" ] && pass "disable kept registrations" || fail "disable changed registrations"
if one -e actions_runner_action=start; then pass "start exits 0"; else fail "start failed"; fi
[ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["enabled"]')" = False ] \
	&& [ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["active"]')" = True ] \
	&& pass "start ran without enabling at boot" || fail "start changed enabled state"
if one -e actions_runner_action=stop; then pass "stop exits 0"; else fail "stop failed"; fi
[ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["active"]')" = False ] && [ "$(var "$one_sim" 'len(f["mounts"])')" = 0 ] \
	&& pass "stop stopped supervisor and unmounted" || fail "stop state wrong"
echo "== self-test on a stopped registered runner preserves its record"
state_before_selftest=$(sha256sum "$one_root/state.json" | awk '{print $1}')
if one -e actions_runner_action=self-test -e actions_runner_repo_id=101; then
	pass "self-test on stopped registered target exits 0"
else
	fail "self-test on stopped registered target failed"
fi
[ "$(sha256sum "$one_root/state.json" | awk '{print $1}')" = "$state_before_selftest" ] \
	&& pass "standalone self-test preserved the existing state record" || fail "self-test overwrote state record"
python3 -I - "$one_root/state.json" <<'PY' && pass "registered stopped runner stayed enabled/registered after self-test" || fail "self-test cleared registration flags"
import json, sys
i = json.load(open(sys.argv[1]))["instances"]["101"]
if i.get("registered") is not True or i.get("enabled") is not True:
    raise SystemExit(1)
PY
if one -e actions_runner_action=enable; then pass "enable exits 0"; else fail "enable failed"; fi
[ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["enabled"]')" = True ] \
	&& [ "$(var "$one_sim" 'f["services"]["infra-actions-runners.service"]["active"]')" = True ] \
	&& pass "enable enabled and started supervisor" || fail "enable state wrong"

# ── 9. unregister, remove, explicit cache purge ──────────────────────────────
echo "== unregister, remove and cache purge"
if one -e actions_runner_action=remove; then fail "removed while still running"; else
	says "$work/one-play.log" "stop/disable the runner service first" && pass "refused remove while service active" || fail "remove active not refused by its check"
fi
if one -e actions_runner_action=unregister; then fail "unregistered while service active"; else
	says "$work/one-play.log" "stop/disable the runner service first" && pass "separated unregister from stopping" || fail "unregister active not refused"
fi
if one -e actions_runner_action=disable; then pass "disable before unregister exits 0"; else fail "disable before unregister failed"; fi
if one -e actions_runner_action=remove; then fail "removed while still registered"; else
	says "$work/one-play.log" "run unregister first" && pass "remove refused until unregister has run" || fail "remove registered not refused"
fi
tok=$(token_requests)
if play_machine_verbose one playbooks/server-actions-runners.yml one-play-verbose.log -e actions_runner_action=unregister; then
	pass "unregister exits 0 (a -vv transcript is searched for secrets)"
else
	fail "unregister failed"
fi
leaks "$work/one-play-verbose.log"
[ "$(token_requests)" = "$((tok + 2))" ] && pass "unregister requested two removal tokens" || fail "unregister tokens: $(token_requests)"
[ "$(rem_writes)" = 2 ] && pass "two remote runners removed" || fail "removal writes: $(rem_writes)"
[ "$(runner_names)" = "['compute-g14-101', 'compute-g14-102']" ] && pass "one's remote runners gone; g14's untouched" || fail "remote after unregister: $(runner_names)"
[ ! -e "$one_root/instances/101/config/.runner" ] && pass "local registration credentials removed" || fail "local registration left"
[ -e "$one_root/caches/101.img" ] && pass "unregister kept cache image for explicit purge" || fail "unregister deleted cache"
tok=$(token_requests)
if one -e actions_runner_action=unregister; then pass "second unregister is a no-op"; else fail "second unregister failed"; fi
[ "$(token_requests)" = "$tok" ] && pass "second unregister requested no token" || fail "re-unregister requested token"
if one -e actions_runner_action=remove; then pass "remove exits 0 after unregister"; else fail "remove failed"; fi
[ ! -e "$one_root/instances/101" ] && [ ! -e "$one_root/instances/102" ] && pass "instance data removed" || fail "instance dirs remain"
[ "$(var "$one_sim" 'len(f["users"])')" = 0 ] && pass "dedicated users removed" || fail "users remain"
[ ! -e "$one_libexec" ] && [ ! -e "$one_systemd/infra-actions-runners.service" ] && pass "support files removed when no instances remain" || fail "support files remain"
[ -e "$one_root/caches/101.img" ] && [ -e "$one_root/caches/102.img" ] && pass "remove retained caches for explicit purge" || fail "remove deleted caches"
[ "$(python3 -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["caches"]))' "$one_root/state.json")" = 2 ] && pass "state records retained caches" || fail "state lost cache records"
if g14 -e actions_runner_action=purge-cache; then fail "purged cache while g14 active"; else
	says "$work/g14-play.log" "stop or disable the runner service before purging" && pass "purge-cache refused while runner active" || fail "active purge not refused"
fi
if one -e actions_runner_action=purge-cache; then pass "explicit cache purge exits 0"; else fail "purge-cache failed"; fi
[ ! -e "$one_root/caches/101.img" ] && [ ! -e "$one_root/caches/102.img" ] && [ ! -e "$one_root/caches/101" ] && pass "cache images and mountpoints purged" || fail "cache remains"
[ "$(python3 -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["caches"]))' "$one_root/state.json")" = 0 ] && pass "state cache registry empty after purge" || fail "state cache registry not empty"

echo "== failed second registration persists only confirmed progress"
control '{"action":"refuse_config","message":"simulated second registration failure","name":"compute-one-102"}'
tok=$(token_requests); regs=$(reg_writes)
if one; then
	fail "install succeeded despite second registration failure"
else
	says "$work/one-play.log" "simulated second registration failure" && pass "second registration failed as injected" || fail "second registration failure not shown"
fi
[ "$(repo_runner acme/private-a compute-one-101 | python3 -I -c 'import json,sys; print(bool(json.load(sys.stdin)))')" = True ] \
	&& pass "first repository registered before the failure" || fail "first repository missing after failure"
[ ! -e "$one_root/instances/102/config/.runner" ] && pass "second repository has no local registration" || fail "failed second registration wrote local config"
python3 -I - "$one_root/state.json" <<'PY' && pass "state records only the confirmed registration" || fail "state got ahead of execution"
import json, sys
s = json.load(open(sys.argv[1]))
i101 = s["instances"].get("101", {})
i102 = s["instances"].get("102", {})
if i101.get("registered") is not True:
    raise SystemExit(1)
if i102.get("registered") is True:
    raise SystemExit(1)
PY
one101_id=$(state | python3 -I -c 'import json,sys; s=json.load(sys.stdin); print(s["repos"]["acme/private-a"]["runners"]["compute-one-101"]["id"])')
control '{"action":"refuse_config","message":null,"name":null}'
tok=$(token_requests); regs=$(reg_writes)
if one; then pass "install after cleared failure reconciles"; else fail "recovery install failed"; fi
[ "$(token_requests)" = "$((tok + 1))" ] && pass "recovery requested only the missing repository token" || fail "recovery tokens: $(token_requests)"
[ "$(reg_writes)" = "$((regs + 1))" ] && pass "recovery registered only the second repository" || fail "recovery registration writes: $(reg_writes)"
[ "$(state | python3 -I -c 'import json,sys; s=json.load(sys.stdin); print(s["repos"]["acme/private-a"]["runners"]["compute-one-101"]["id"])')" = "$one101_id" ] \
	&& pass "recovery did not replace the first registration" || fail "recovery replaced first registration"

echo "== filtered install/update leave other approved instances untouched"
python3 -I - "$one_root/state.json" <<'PY' && pass "fixture: both approved instances enabled/registered" || fail "fixture flags wrong"
import json, sys
i = json.load(open(sys.argv[1]))["instances"]
if not all(i[r].get("enabled") and i[r].get("registered") for r in ("101", "102")):
    raise SystemExit(1)
PY
[ "$(var "$one_sim" 'f["transient"]["infra-actions-runner-102.service"]["active"]')" = True ] \
	&& pass "fixture: approved non-target 102 is active" || fail "fixture 102 not active"
for op in install update; do
	args=(-e actions_runner_repo_id=101)
	if [ "$op" = update ]; then args=(-e actions_runner_action=update -e actions_runner_repo_id=101); fi
	if one "${args[@]}"; then pass "filtered $op with both approved exits 0"; else fail "filtered $op with both approved failed"; fi
	python3 -I - "$one_root/state.json" <<'PY' && [ "$(var "$one_sim" 'f["transient"]["infra-actions-runner-102.service"]["active"]')" = True ] \
		&& pass "filtered $op left active approved 102 untouched" || fail "filtered $op changed active 102"
import json, sys
i = json.load(open(sys.argv[1]))["instances"]
if not all(i[r].get("enabled") and i[r].get("registered") for r in ("101", "102")):
    raise SystemExit(1)
PY
done
# Stop only 102 in the stub state; filtered install/update must keep its flags but
# not treat it as excluded or re-enable/start it.
python3 -I - "$one_sim/fake.json" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
d["transient"].pop("infra-actions-runner-102.service", None)
d["mounts"] = {k: v for k, v in d["mounts"].items() if "/instances/102/" not in k and "/caches/102" not in k}
json.dump(d, open(p, "w"))
PY
for op in install update; do
	args=(-e actions_runner_repo_id=101)
	if [ "$op" = update ]; then args=(-e actions_runner_action=update -e actions_runner_repo_id=101); fi
	if one "${args[@]}"; then pass "filtered $op with stopped approved 102 exits 0"; else fail "filtered $op with stopped approved 102 failed"; fi
	python3 -I - "$one_root/state.json" <<'PY' && [ "$(var "$one_sim" 'f["transient"].get("infra-actions-runner-102.service", {}).get("active")')" != True ] \
		&& pass "filtered $op kept stopped approved 102 enabled/registered and stopped" || fail "filtered $op cleared or started stopped 102"
import json, sys
i = json.load(open(sys.argv[1]))["instances"]
if i["101"].get("enabled") is not True or i["101"].get("registered") is not True:
    raise SystemExit(1)
if i["102"].get("enabled") is not True or i["102"].get("registered") is not True:
    raise SystemExit(1)
PY
done

echo "== reduced and empty allowlists are authoritative for start and restart"
# Stop both while both are still configured, then reduce the allowlist to A.
if one -e actions_runner_action=stop; then pass "stop before reducing allowlist exits 0"; else fail "stop before allowlist change failed"; fi
echo "== filtered operation after host stop refuses to start approved stopped non-target"
state_before_filtered=$(sha256sum "$one_root/state.json" | awk '{print $1}')
tok=$(token_requests); run_before=$(calls "$one_sim" systemd-run '')
for op in install update; do
	args=(-e actions_runner_repo_id=101)
	if [ "$op" = update ]; then args=(-e actions_runner_action=update -e actions_runner_repo_id=101); fi
	if one "${args[@]}"; then
		fail "filtered $op started approved stopped non-target via supervisor"
	else
		says "$work/one-play.log" "would start approved non-target repository id 102" \
			&& says "$work/one-play.log" "start the whole service explicitly first" \
			&& pass "filtered $op after host stop refused before mutation with guidance" \
			|| fail "filtered $op refusal not by the supervisor-start check"
	fi
done
[ "$(sha256sum "$one_root/state.json" | awk '{print $1}')" = "$state_before_filtered" ] \
	&& [ "$(token_requests)" = "$tok" ] && [ "$(calls "$one_sim" systemd-run '')" = "$run_before" ] \
	&& [ "$(var "$one_sim" 'len(f["mounts"])')" = 0 ] \
	&& pass "filtered refusal after stop changed nothing" || fail "filtered refusal after stop mutated"
cp "$work/repos.json" "$work/repos.both.json"
printf '%s\n' '{"repositories":[{"id":101,"full_name":"acme/private-a"}]}' > "$work/repos.json"
if one -e actions_runner_repo_id=101; then pass "filtered install reconciles complete reduced allowlist"; else fail "filtered install with reduced allowlist failed"; fi
[ -s "$one_sim/system-start-invocations" ] \
	&& pass "starting the supervisor ran the real system-start helper against stubs" || fail "system-start helper was not exercised"
python3 -I - "$one_root/state.json" <<'PY' && pass "reduced allowlist disables excluded instance in state" || fail "excluded instance still enabled"
import json, sys
i = json.load(open(sys.argv[1]))["instances"]
if i["101"].get("enabled") is not True or i["102"].get("enabled") is not False:
    raise SystemExit(1)
PY
[ "$(var "$one_sim" 'f["transient"]["infra-actions-runner-101.service"]["active"]')" = True ] \
	&& [ "$(var "$one_sim" 'f["transient"].get("infra-actions-runner-102.service", {}).get("active")')" != True ] \
	&& pass "reduced allowlist runs only approved A, never excluded B" || fail "reduced allowlist started excluded instance"
# Restart the supervisor on the stopped state and verify B stays excluded.
if one -e actions_runner_action=disable; then pass "disable before restart exits 0"; else fail "disable before restart failed"; fi
rm -rf "$one_run"
if env SIM_STATE_DIR="$one_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" \
	python3 "$repo/bin/actions-runner" system-start --root "$one_root" --runtime-root "$one_run" > "$work/helper.log" 2>&1; then
	pass "system-start after allowlist reduction exits 0"
else
	fail "system-start after reduction failed"; tail -n 10 "$work/helper.log"
fi
[ "$(var "$one_sim" 'sorted(k for k,v in f["transient"].items() if v.get("active"))')" = "['infra-actions-runner-101.service']" ] \
	&& pass "restart starts only the approved instance" || fail "restart reintroduced excluded instance"
# Make both enabled again, stop, reduce allowlist to A, and prove a filtered UPDATE
# also reconciles excluded B instead of letting start_main launch it.
cp "$work/repos.both.json" "$work/repos.json"
if one; then pass "full allowlist install re-enables both for filtered-update test"; else fail "full allowlist re-enable failed"; fi
if one -e actions_runner_action=stop; then pass "stop before filtered update exits 0"; else fail "stop before filtered update failed"; fi
printf '%s\n' '{"repositories":[{"id":101,"full_name":"acme/private-a"}]}' > "$work/repos.json"
if one -e actions_runner_action=update -e actions_runner_repo_id=101; then
	pass "filtered update reconciles complete reduced allowlist"
else
	fail "filtered update failed"
fi
python3 -I - "$one_root/state.json" <<'PY' && pass "filtered update disables excluded instance" || fail "filtered update left excluded enabled"
import json, sys
i = json.load(open(sys.argv[1]))["instances"]
if i["101"].get("enabled") is not True or i["102"].get("enabled") is not False:
    raise SystemExit(1)
PY
[ "$(var "$one_sim" 'f["transient"]["infra-actions-runner-101.service"]["active"]')" = True ] \
	&& [ "$(var "$one_sim" 'f["transient"].get("infra-actions-runner-102.service", {}).get("active")')" != True ] \
	&& pass "filtered update starts only approved A, never excluded B" || fail "filtered update started excluded instance"
# Empty allowlist with a filter still disables every instance and starts nothing.
if one -e actions_runner_action=stop; then pass "stop before empty allowlist exits 0"; else fail "stop before empty allowlist failed"; fi
printf '%s\n' '{"repositories":[]}' > "$work/repos.json"
if one -e actions_runner_action=install -e actions_runner_repo_id=101; then
	pass "filtered install reconciles empty allowlist"
else
	fail "filtered install with empty allowlist failed"
fi
python3 -I - "$one_root/state.json" <<'PY' && pass "empty allowlist disables every instance" || fail "empty allowlist left instances enabled"
import json, sys
i = json.load(open(sys.argv[1]))["instances"]
if any(v.get("enabled") for v in i.values()):
    raise SystemExit(1)
PY
if one -e actions_runner_action=start; then fail "start ran with empty allowlist"; else
	says "$work/one-play.log" "no approved, verified, registered runners to start" && pass "start refused empty allowlist" || fail "empty allowlist start not refused by its check"
fi
rm -f "$one_sim/fake.json"
if env SIM_STATE_DIR="$one_sim" SIM_SYSROOT="$work/sysroot-one" SIM_MOCK_URL="$api" PATH="$fakebin:$PATH" \
	python3 "$repo/bin/actions-runner" system-start --root "$one_root" --runtime-root "$one_run" > "$work/helper.log" 2>&1; then
	pass "system-start with empty allowlist exits 0"
else
	fail "system-start with empty allowlist failed"
fi
[ "$(python3 -I -c 'import json,os,sys; p=sys.argv[1]; print(sum(1 for v in json.load(open(p)).get("transient", {}).values() if v.get("active")) if os.path.exists(p) else 0)' "$one_sim/fake.json")" = 0 ] \
	&& pass "restart starts nothing under an empty allowlist" || fail "restart started excluded entries under empty allowlist"
cp "$work/repos.both.json" "$work/repos.json"

echo
echo "command logs searched for secret markers:"
if grep -qE 'SIMTOKEN-|sim-admin-token|sim-runner-credential-marker' "$one_sim/commands.log" "$g14_sim/commands.log" 2>/dev/null; then
	fail "a secret marker appeared in fake command logs"
else
	pass "no secret marker in fake command logs"
fi
rm -f "$repo/ansible/inventory.actions-sim"
rm -rf "$repo/bin/__pycache__" "$repo/sim/actions-runners/__pycache__" "$repo/ansible/callback_plugins/__pycache__"
checkout_after=$(git -C "$repo" status --porcelain --untracked-files=all)
if [ "$checkout_after" = "$checkout_before" ]; then
	pass "simulation left the checkout clean (no new untracked files)"
else
	fail "simulation dirtied the checkout: $checkout_after"
fi
if [ "$fails" -gt 0 ]; then echo "$fails check(s) FAILED"; exit 1; fi
echo "all checks passed"
