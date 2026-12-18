# День 33. Мониторинг и агент-наблюдатель

Сайт и сервер помощника по брифу съёмки, как в дне 32, плюс Prometheus, Grafana и агент-наблюдатель. День 31 и `.github/workflows/day31.yml` не менялись. Сервер дня 33 слушает порт `8783`. Сайт в разработке открывается на `5175`, чтобы не занять `5173` дня 31 и `5174` дня 32.

Ключ `DEEPSEEK_API_KEY` читает только сервер.

## Запуск без Docker

Из каталога `day33`:

```sh
npm ci
npm run dev
```

Сервер: `http://127.0.0.1:8783`. Сайт: `http://127.0.0.1:5175`. Vite проксирует `/api` и `/metrics` на сервер.

Ключ положите в `day33/.env` (образец: `.env.example`). Если файла нет, сервер смотрит `day02/.env`. Без ключа список брифов открывается, а `POST /api/assistant` отвечает `no_key` и модель не вызывает.

Проверки: `npm test`. Сборка: `npm run build`.

Живой прогон четырёх сценариев помощника, если ключ есть:

```sh
npm run live
```

Результат пишется в `runs.json`. Если ключа нет, файл честно говорит, что модель не вызывалась.

Сводка наблюдателя без браузера:

```sh
npm run observer -- --window 15m
npm run observer -- --ask "Что происходит с сервисом?" --window 1h
npm run observer -- --alerts --window 15m
```

## Docker

На машине с Docker Compose v2:

```sh
./up.sh
```

Это `docker compose up -d --build`. Одной командой поднимаются `backend`, `web`, `prometheus` и `grafana`.

| Что | Порт по умолчанию | Адрес |
| --- | --- | --- |
| Сайт и API | `WEB_PORT=8083` | `http://хост:8083` |
| Prometheus UI и HTTP API | `PROMETHEUS_PORT=9090` | `http://хост:9090` |
| Grafana | `GRAFANA_PORT=3000` | `http://хост:3000` |

Prometheus внутри сети Docker скрейпит `backend:8783/metrics` каждые 15 секунд. Хранение: 7 дней и не больше 200 МБ. У Prometheus и Grafana `mem_limit: 256m`. У бэкенда 384 МБ, у nginx 64 МБ.

Grafana открыта для анонимного просмотра только на чтение. Вход администратора: пользователь `GRAFANA_ADMIN_USER` (по умолчанию `admin`) и пароль `GRAFANA_ADMIN_PASSWORD` (по умолчанию `day33`). Телеметрия Grafana выключена. Дашборд «День 33. Мониторинг брифа» ставится сам: запросы в минуту, задержка, токены, стоимость в USD, вызовы инструментов, ошибки и повторы.

Через сайт дополнительно доступен HTTP API Prometheus: `http://хост:8083/prometheus/api/v1/query?query=up`. Интерфейс Prometheus удобнее открывать на порту 9090.

Контейнеры дня 33 называются проектом `day33-assistant` и не делят порты с днём 31. День 31 на VPS часто слушает порт 80 через свой секрет `WEB_PORT`. День 33 этот секрет не читает.

## Метрики

Каждый вызов модели пишет:

- токены `prompt`, `completion`, `total` из поля `usage`; если его нет, оценка `длина текста / 4` и флаг `estimated: true`
- стоимость в USD по тарифу `INPUT_USD_PER_MILLION` и `OUTPUT_USD_PER_MILLION` (по умолчанию 0.14 и 0.28 за миллион токенов модели `deepseek-flash`, числа можно сменить)
- время запроса и время каждого вызова модели
- инструменты по имени и статусу `ok` или `error`
- ошибки `llm_error`, `llm_timeout`, `tool_error`, `http_error`
- повторы: на 408, 429, 500, 502, 503, 504 и на обрыв по таймауту сервер вызывает модель снова, до `LLM_MAX_RETRIES` (по умолчанию 2)

`GET /metrics` отдаёт счётчики, гистограммы и датчики дневного и часового расхода и бюджета.

Журнал запросов лежит в `MONITORING_DIR/requests.jsonl` (в Docker это volume `/data`). API:

- `GET /api/monitoring/summary?window=15m|1h|24h`
- `GET /api/monitoring/requests?window=1h&sort=cost|latency&limit=20`
- `GET /api/monitoring/alerts?window=15m`
- `GET /api/monitoring/meta`

Срочный алерт ставится, если за окно доля запросов с ошибкой выше 20% и запросов не меньше 3, или если расход за сутки UTC больше `BUDGET_USD_DAILY` (по умолчанию 1), или расход за текущий час UTC больше `BUDGET_USD_HOURLY` (по умолчанию 0.25).

## Наблюдатель

Вкладка «Мониторинг и Наблюдатель» и API:

- `POST /api/observer/ask` с телом `{ "question": "Что происходит с сервисом?", "window": "15m" }`
- `GET /api/observer/report?window=1h` и `?format=markdown`
- `GET /api/observer/alerts?window=15m`

Если ключ модели есть, наблюдатель сам выбирает инструменты через tool calling. Текст ответа собирается из данных инструментов: цифры, которых инструменты не вернули, в ответ не попадают. Если ключа нет или модель не вызвала инструменты, тот же набор инструментов вызывает планировщик.

Инструменты: `query_prometheus` (ходит в `PROMETHEUS_URL/api/v1/query` и `query_range`), `get_monitoring_summary`, `get_expensive_requests`, `get_slow_requests`, `get_recent_errors`, `get_alert_status`.

Если задан `ALERT_WEBHOOK_URL`, вызов отчёта или алертов отправляет туда JSON. Отдельного вечного таймера в процессе нет: сводку забирает внешний планировщик этими адресами.

## Поломка для проверки

`GET /api/monitoring/fault` и `POST /api/monitoring/fault` с телом `{ "mode": "none|llm_error|tool_error|high_latency", "latencyMs": 800 }`.

- `none`: обычная работа
- `llm_error`: вместо сети модель получает HTTP 503, срабатывают настоящие повторы, в метриках остаётся `llm_error`
- `tool_error`: первый инструмент запроса (например `filter_briefs` или `get_brief`) возвращает ошибку
- `high_latency`: перед вызовом модели ждёт `latencyMs`

Без ключа модели поломка `llm_error` не создаёт вызовов: сервер отвечает `no_key` раньше. Наблюдатель в этом случае пишет, что режим включён, а запросов с ошибкой модели в окне нет.

## Выкладка на VPS

Workflow `.github/workflows/day33.yml` на pull request и на push в `main` гоняет `npm test` и `npm run build`, если изменились `day33/**` или сам workflow. Push в `main` копирует каталог в `/opt/day33` и запускает `docker compose up -d --build`, затем проверяет `/api/health`, `/metrics`, Prometheus `/-/ready` и Grafana `/api/health`.

Секреты те же, что у дня 31: `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY`, `DEEPSEEK_API_KEY`. Необязательные: `VPS_PORT`, `DEEPSEEK_MODEL`, `ALERT_WEBHOOK_URL`. Каталог на сервере всегда `/opt/day33`. Порты всегда 8083, 9090 и 3000. Секреты `VPS_APP_DIR` и `WEB_PORT` дня 31 не используются, чтобы не затереть `/opt/day31` и не занять порт 80.

Один раз на VPS, если у пользователя SSH нет права создать каталог в `/opt` и нет sudo без пароля:

```sh
sudo mkdir -p /opt/day33
sudo chown "$USER" /opt/day33
```

Если каталога нет, workflow сначала пробует `mkdir`, потом `sudo -n`. Без прав шаг деплоя пишет эту же команду и останавливается.

Пользователь уже должен быть в группе `docker`, как для дня 31.
