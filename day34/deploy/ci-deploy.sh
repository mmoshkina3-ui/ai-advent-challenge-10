#!/bin/sh
# Запускается на GitHub Actions после проверки секретов. Ключ в лог не печатает.
# Каталог всегда /opt/day34. Каталог и порт сайта дня 31 сюда не подставляются:
# иначе новый деплой затёр бы день 31 или занял его порт.
set -eu

ROOT="$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

cleanup() {
  rm -f /tmp/day34.env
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
key = ssh_dir / "day34_deploy"
key.write_text(raw)
key.chmod(0o600)

directory = "/opt/day34"
Path("/tmp/day34-app-dir").write_text(directory)

def pick(name: str, fallback: str) -> str:
    value = (os.environ.get(name) or "").strip()
    return value or fallback

lines = [
    "DEEPSEEK_API_KEY=" + os.environ["DEEPSEEK_API_KEY"],
    "DEEPSEEK_MODEL=" + pick("DEEPSEEK_MODEL", "deepseek-flash"),
    "WEB_PORT=" + pick("WEB_PORT", "8084"),
    "PROMETHEUS_PORT=" + pick("PROMETHEUS_PORT", "9091"),
    "GRAFANA_PORT=" + pick("GRAFANA_PORT", "3001"),
    "COST_PROFILE=" + pick("COST_PROFILE", "optimized"),
    "MODEL_PRIMARY=" + pick("MODEL_PRIMARY", "deepseek-flash"),
    "MODEL_CHEAP=" + pick("MODEL_CHEAP", "deepseek-flash"),
    "MODEL_FALLBACK=" + pick("MODEL_FALLBACK", "deepseek-flash"),
    "LLM_TIMEOUT_MS=" + pick("LLM_TIMEOUT_MS", "12000"),
    "PRIMARY_INPUT_USD_PER_MILLION=" + pick("PRIMARY_INPUT_USD_PER_MILLION", "0.27"),
    "PRIMARY_OUTPUT_USD_PER_MILLION=" + pick("PRIMARY_OUTPUT_USD_PER_MILLION", "1.10"),
    "CHEAP_INPUT_USD_PER_MILLION=" + pick("CHEAP_INPUT_USD_PER_MILLION", "0.14"),
    "CHEAP_OUTPUT_USD_PER_MILLION=" + pick("CHEAP_OUTPUT_USD_PER_MILLION", "0.28"),
    "INPUT_USD_PER_MILLION=" + pick("INPUT_USD_PER_MILLION", "0.14"),
    "OUTPUT_USD_PER_MILLION=" + pick("OUTPUT_USD_PER_MILLION", "0.28"),
    "BUDGET_USD_DAILY=" + pick("BUDGET_USD_DAILY", "1"),
    "BUDGET_USD_HOURLY=" + pick("BUDGET_USD_HOURLY", "0.25"),
    "ALERT_ERROR_RATE=" + pick("ALERT_ERROR_RATE", "0.2"),
    "ALERT_MIN_REQUESTS=" + pick("ALERT_MIN_REQUESTS", "3"),
    "ALERT_WEBHOOK_URL=" + pick("ALERT_WEBHOOK_URL", ""),
    "GRAFANA_ADMIN_USER=" + pick("GRAFANA_ADMIN_USER", "admin"),
    "GRAFANA_ADMIN_PASSWORD=" + pick("GRAFANA_ADMIN_PASSWORD", "day34"),
    "LLM_MAX_RETRIES=" + pick("LLM_MAX_RETRIES", "2"),
    "FAULT_LATENCY_MS=" + pick("FAULT_LATENCY_MS", "800"),
]
env_file = Path("/tmp/day34.env")
env_file.write_text("\n".join(lines) + "\n")
env_file.chmod(0o600)
PY

PORT="${VPS_PORT:-22}"
DIR="$(cat /tmp/day34-app-dir)"
KEY="$HOME/.ssh/day34_deploy"
TARGET="${VPS_USER}@${VPS_HOST}"
KNOWN="-o StrictHostKeyChecking=accept-new -o IdentitiesOnly=yes"

ssh -i "$KEY" -p "$PORT" $KNOWN "$TARGET" sh -s <<EOF
set -eu
dir='$DIR'
if [ -d "\$dir" ] && [ -w "\$dir" ]; then
  exit 0
fi
if mkdir -p "\$dir" 2>/dev/null && [ -w "\$dir" ]; then
  exit 0
fi
# sudo -n mkdir -p /opt/day34 && sudo -n chown "$USER" /opt/day34
USER="\$(id -un)"
if sudo -n mkdir -p /opt/day34 && sudo -n chown "\$USER" /opt/day34 && [ -w /opt/day34 ]; then
  exit 0
fi
echo "Не удалось создать /opt/day34: нет прав на запись в /opt."
echo "На VPS один раз: sudo -n mkdir -p /opt/day34 && sudo -n chown \"\$USER\" /opt/day34"
exit 1
EOF
rsync -az --delete \
  --exclude node_modules \
  --exclude dist \
  --exclude data \
  --exclude .expo \
  --exclude .env \
  --exclude coverage \
  -e "ssh -i $KEY -p $PORT $KNOWN" \
  day34/ "$TARGET:$DIR/"
scp -i "$KEY" -P "$PORT" $KNOWN /tmp/day34.env "$TARGET:$DIR/.env"
ssh -i "$KEY" -p "$PORT" $KNOWN "$TARGET" "cd '$DIR' && sh deploy/remote-up.sh"
