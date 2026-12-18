#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

env_value() {
  key="$1"
  fallback="$2"
  if [ ! -f .env ]; then
    printf '%s' "$fallback"
    return
  fi
  value="$(grep -E "^${key}=" .env | head -n 1 | cut -d= -f2- || true)"
  if [ -n "$value" ]; then
    printf '%s' "$value"
  else
    printf '%s' "$fallback"
  fi
}

WEB_PORT="$(env_value WEB_PORT 8084)"
PROMETHEUS_PORT="$(env_value PROMETHEUS_PORT 9091)"
GRAFANA_PORT="$(env_value GRAFANA_PORT 3001)"

docker compose up -d --build
docker compose ps

wait_url() {
  url="$1"
  name="$2"
  i=0
  while [ "$i" -lt 40 ]; do
    if curl -fsS "$url" >/dev/null; then
      echo "$name ok: $url"
      return 0
    fi
    i=$((i + 1))
    sleep 3
  done
  echo "$name не ответил: $url"
  docker compose ps
  docker compose logs --tail 80
  return 1
}

wait_url "http://127.0.0.1:${WEB_PORT}/api/health" "health"
wait_url "http://127.0.0.1:${WEB_PORT}/metrics" "metrics"
wait_url "http://127.0.0.1:${PROMETHEUS_PORT}/-/ready" "prometheus"
wait_url "http://127.0.0.1:${GRAFANA_PORT}/api/health" "grafana"
