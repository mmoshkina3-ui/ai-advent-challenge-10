#!/bin/sh
# Запускается на GitHub Actions после проверки секретов. Ключ в лог не печатает.
set -eu

ROOT="$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

cleanup() {
  rm -f /tmp/day31.env
}
trap cleanup EXIT

python3 - <<'PY'
import os
from pathlib import Path

raw = os.environ["VPS_SSH_KEY"]
if raw.count("\n") < 2 and "\\n" in raw:
    raw = raw.replace("\\n", "\n")
if not raw.endswith("\n"):
    raw += "\n"

ssh_dir = Path.home() / ".ssh"
ssh_dir.mkdir(mode=0o700, exist_ok=True)
key = ssh_dir / "day31_deploy"
key.write_text(raw)
key.chmod(0o600)

directory = os.environ.get("VPS_APP_DIR") or "/opt/day31"
allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./-")
if not directory.startswith("/") or any(ch not in allowed for ch in directory):
    raise SystemExit("VPS_APP_DIR должен быть абсолютным путём из букв, цифр, _, ., / и -")
Path("/tmp/day31-app-dir").write_text(directory)

model = os.environ.get("DEEPSEEK_MODEL") or "deepseek-flash"
web = os.environ.get("WEB_PORT") or "8080"
env_file = Path("/tmp/day31.env")
env_file.write_text(
    "DEEPSEEK_API_KEY="
    + os.environ["DEEPSEEK_API_KEY"]
    + "\nDEEPSEEK_MODEL="
    + model
    + "\nWEB_PORT="
    + web
    + "\n"
)
env_file.chmod(0o600)
PY

PORT="${VPS_PORT:-22}"
DIR="$(cat /tmp/day31-app-dir)"
KEY="$HOME/.ssh/day31_deploy"
TARGET="${VPS_USER}@${VPS_HOST}"
KNOWN="-o StrictHostKeyChecking=accept-new -o IdentitiesOnly=yes"

ssh -i "$KEY" -p "$PORT" $KNOWN "$TARGET" "mkdir -p '$DIR'"
rsync -az --delete \
  --exclude node_modules \
  --exclude dist \
  --exclude .expo \
  --exclude .env \
  --exclude coverage \
  -e "ssh -i $KEY -p $PORT $KNOWN" \
  day31/ "$TARGET:$DIR/"
scp -i "$KEY" -P "$PORT" $KNOWN /tmp/day31.env "$TARGET:$DIR/.env"
ssh -i "$KEY" -p "$PORT" $KNOWN "$TARGET" "cd '$DIR' && sh deploy/remote-up.sh"
