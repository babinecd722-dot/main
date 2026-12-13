#!/bin/bash
# Prepare the same Telegram checkout and module overlay as the IPA workflow.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python3 - "$root" "${1:-$root/telegram-ios}" <<'PY'
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

try:
    import yaml
except ImportError:
    sys.exit("Install PyYAML in the active Python environment before running setup.sh")

root = Path(sys.argv[1])
target = Path(sys.argv[2]).absolute()
if target.exists() or target.is_symlink():
    sys.exit(f"Refusing to overwrite {target}. Pass a new directory to setup.sh.")

workflow = yaml.safe_load((root / ".github/workflows/build-aorusgram.yml").read_text())
job = workflow["jobs"]["build"]
commit = job["env"]["TELEGRAM_IOS_COMMIT"]
version = job["env"]["TELEGRAM_IOS_VERSION"]
if not re.fullmatch(r"[a-f0-9]{40}", commit):
    sys.exit("Invalid Telegram commit in build workflow")

# Use only the repository's source injection step. It assumes the CI directory
# layout and needs neither signing credentials nor production keys.
[injection] = [step["run"] for step in job["steps"] if step.get("name") == "Inject AorusGram sources"]
if "${{" in injection:
    sys.exit("The injection step now requires GitHub Actions expressions")

def git(*args):
    subprocess.run(["git", "-C", target, *args], check=True)

target.mkdir()
git("init", "--quiet")
git("remote", "add", "origin", "https://github.com/TelegramMessenger/Telegram-iOS.git")
git("fetch", "--depth=1", "origin", commit)
git("checkout", "--detach", commit)
if json.loads((target / "versions.json").read_text())["app"] != version:
    sys.exit("Pinned Telegram version disagrees with versions.json")
git("submodule", "update", "--init", "--depth=1", "--jobs=4")

with tempfile.TemporaryDirectory(prefix="aorus-setup-") as directory:
    work = Path(directory)
    (work / "aorusgram").symlink_to(root, target_is_directory=True)
    (work / "telegram-ios").symlink_to(target, target_is_directory=True)
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", injection], cwd=work,
                   env={**os.environ, "RUNNER_TEMP": directory}, check=True)

print(f"Telegram iOS {version} ({commit}) with AorusGram sources prepared at {target}")
print("Use Build AorusGram IPA in GitHub Actions for branding, release checks and packaging.")
PY
