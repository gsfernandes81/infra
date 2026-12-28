"""Compare effective installed mounts privately, including Compose overrides."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


def matches(project, expected):
    if project.resolve(strict=True) != project:
        return False
    for path in (project, project / 'compose.yaml', *project.glob('compose.override.y*ml')):
        info = path.lstat()
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            return False
        if path != project and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            return False
    result = subprocess.run(['docker', 'compose', 'config', '--format', 'json'],
                            cwd=project, capture_output=True, check=True)
    config = json.loads(result.stdout)
    mounts = config.get('x-required-mounts')
    return (config.get('name') == project.name and isinstance(mounts, list)
            and all(isinstance(path, str) for path in mounts)
            and sorted(mounts) == sorted(expected))


try:
    valid = matches(Path(sys.argv[1]), sys.argv[2:])
except (OSError, ValueError, AttributeError, RuntimeError, subprocess.SubprocessError):
    valid = False
if not valid:
    sys.exit('Reconcile installed Compose files and x-required-mounts with the controller before starting')
