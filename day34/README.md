# День 34. Надёжность и стоимость под нагрузкой

Сайт и сервер помощника по брифу съёмки, как в дне 33, плюс кэш, более короткий промпт, выбор дешёвой модели, лимиты, очередь и запасной ответ, если модель недоступна. Дни 01-33 и workflow `day31.yml` и `day33.yml` не менялись.

Сервер слушает порт `8784`. Сайт в разработке открывается на `5176`. Ключ `DEEPSEEK_API_KEY` читает только сервер.

## Запуск без Docker

Из каталога `day34`:

```sh
npm ci
npm run dev
```

Сервер: `http://127.0.0.1:8784`. Сайт: `http://127.0.0.1:5176`. Vite проксирует `/api` и `/metrics` на сервер.

Ключ положите в `day34/.env` (образец: `.env.example`). Если файла нет, сервер смотрит `day02/.env`. Без ключа список брифов открывается, а помощник отвечает по сохранённым данным и справочнику, не вызывая модель. В ответе стоит `degraded: true`.

Проверки: `npm test`. Сборка: `npm run build`.

Сравнение профилей на локальной заглушке, без живого провайдера:

```sh
npm run benchmark
```

Нагрузка, лимиты, бюджет и отключение модели на той же заглушке:

```sh
npm run loadtest
```

Живой прогон модели, если ключ есть:

```sh
npm run live
```

Если ключа нет, `runs.json` честно говорит, что модель не вызывалась. Цифры из `benchmark-local.json` и `loadtest-local.json` получены локальной заглушкой. Это не счёт DeepSeek.

## Профиль baseline и optimized

`COST_PROFILE=optimized` (по умолчанию) или `baseline`. Тот же выбор можно передать в теле запроса полем `profile` или заголовком `X-Cost-Profile`.

| | baseline, как день 33 | optimized, день 34 |
| --- | --- | --- |
| Кэш | выключен | LRU/TTL, ключ из нормализованного вопроса и версии брифов |
| Промпт | длинные инструкции и вся база знаний | короткий текст и 0-2 фрагмента, если вопрос про свет, локацию, кадры или правила |
| Модель | только основная | простой вопрос на дешёвый тариф, создание и многошаговый запрос на основной |
| Инструменты | подробные схемы | короткие описания, `search_knowledge` остаётся |

Подтверждённое `create_brief` или `update_brief` увеличивает версию данных и очищает кэш. В ответе из кэша стоит `cached: true`.

Модели: `MODEL_PRIMARY`, `MODEL_CHEAP`, запасная `MODEL_FALLBACK`. Если провайдер отвечает, что модели нет, сервер один раз пробует запасную. Тарифы: `PRIMARY_*_USD_PER_MILLION` и `CHEAP_*_USD_PER_MILLION`. В ответе и в метриках есть `modelTier`: `cheap` или `primary`.

## Лимиты и бюджет

Лимит на пользователя считается по заголовку `X-User-Id`, полю `userId` или по IP. Окна скользящие: `USER_RATE_LIMIT_PER_MIN` (10) и `USER_RATE_LIMIT_PER_DAY` (100). При превышении HTTP `429`, заголовок `Retry-After` и русский текст.

Дневной бюджет `BUDGET_USD_DAILY` по умолчанию `$1`. На 100% новые вызовы модели не уходят. Ответ содержит `status: budget_exceeded`. Кэш и `GET /api/briefs` продолжают работать. Бюджет и лимиты меняются через `POST /api/monitoring/limits`.

Очередь: `MAX_CONCURRENT_LLM=2`, `MAX_QUEUE_SIZE=12`, `QUEUE_TIMEOUT_MS=15000`. Лишние запросы ждут. Если очередь полна, HTTP `503` и `Retry-After`.

Таймаут модели `LLM_TIMEOUT_MS` (12000), повторы `LLM_MAX_RETRIES` (2) с экспоненциальной паузой и случайной добавкой.

## Если модель недоступна

Режимы поломки: `none`, `llm_error`, `llm_timeout`, `llm_down`, `tool_error`, `high_latency`. Адрес: `POST /api/monitoring/fault`.

При `llm_down`, открытом circuit breaker, отсутствии ключа, ошибке или таймауте сервер не отдаёт пустую страницу и не сырой `502`. Ответ HTTP `200`, `degraded: true`. Вопрос про число или список брифов и про свет или правила закрывается данными хранилища и справочника. В тексте есть фраза «ИИ-модель сейчас временно недоступна, показываю данные напрямую из сервиса». Сложный запрос честно предлагает повторить позже.

## Метрики

`GET /metrics` отдаёт прежние счётчики дня 33 и новые: `day34_cache_hits_total`, `day34_cache_misses_total`, `day34_rate_limited_total`, `day34_budget_blocked_total`, `day34_degraded_responses_total`, `day34_queue_depth`, `day34_queue_in_flight`, `day34_queue_wait_ms`, `day34_queue_rejected_total`, `day34_model_tier_requests_total`. Те же величины продублированы короткими именами без префикса `day34_`.

Снимок для вкладки: `GET /api/monitoring/reliability`. Сброс кэша: `POST /api/monitoring/cache/reset`. Локальное сравнение профилей: `POST /api/monitoring/benchmark`.

## Docker

```sh
./up.sh
```

Проект compose называется `day34-resilient`.

| Что | Порт по умолчанию | Адрес |
| --- | --- | --- |
| Сайт и API | `WEB_PORT=8084` | `http://хост:8084` |
| Prometheus | `PROMETHEUS_PORT=9091` | `http://хост:9091` |
| Grafana | `GRAFANA_PORT=3001` | `http://хост:3001` |

Лимиты памяти: бэкенд 192 МБ, nginx 48 МБ, Prometheus 160 МБ, Grafana 192 МБ. Дашборд «День 34. Надёжность и стоимость» ставится сам. Анонимный просмотр Grafana только на чтение. Пароль администратора по умолчанию `day34`.

## Выкладка на VPS

Workflow `.github/workflows/day34.yml` на pull request и на push в `main` гоняет `npm test` и `npm run build`. Push в `main` копирует каталог в `/opt/day34` и запускает compose. Если каталога нет, скрипт выполняет `sudo -n mkdir -p /opt/day34 && sudo -n chown "$USER" /opt/day34`.

Порты на сервере: 8084, 9091 и 3001. Каталоги и порты дней 31 и 33 не используются.

Секреты те же: `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY`, `DEEPSEEK_API_KEY`. Необязательные: `VPS_PORT`, `DEEPSEEK_MODEL`, `ALERT_WEBHOOK_URL`.
