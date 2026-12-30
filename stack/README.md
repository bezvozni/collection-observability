# Стек телеметрии: Alloy + Loki + Prometheus + Tempo

Решение [D-036](../coordination/DECISIONS.md). Готовые инструменты вместо самописной шины (шина снята в
D-042): программы шлют OTLP по навыку [telemetry](../skills/telemetry/SKILL.md) (OpenTelemetry, D-041),
Grafana :8890 показывает логи, метрики и трассы через встроенные источники Loki, Prometheus и Tempo и
приложения Logs/Metrics/Traces Drilldown. Tempo добавлен в D-046.

```
программы (OTLP/HTTP) ──► 127.0.0.1:4318 Alloy ─┬─ логи ────► Loki :3100 (/otlp)
                                                 ├─ метрики ─► Prometheus :9090 (/api/v1/otlp)
                                                 └─ трассы ──► Tempo (внутри сети стека, :4318)
                                                               └─ карта сервисов и метрики спанов ─► Prometheus (remote write)
Grafana :8890 (Windows) ◄── 127.0.0.1:3100, 127.0.0.1:9090, 127.0.0.1:3200
```

**Tempo** хранит трассы. Трасса — путь одного запроса через программы со временем каждого шага: сборщик →
шлюз → сессия → маршрут → решатель → ответ сайта. По ней видно, на каком шаге и в каком запросе медленно
или ошибка. Из трасс Tempo сам строит карту сервисов (кто кого вызывает, как часто, как долго, с какими
ошибками) и пишет её метриками в Prometheus. В Grafana строка лога с `trace_id` открывает свою трассу, а
спан — свои логи и метрики.

| Сервис | Образ (закреплён по дайджесту индекса) | Порт на 127.0.0.1 | Данные (том Docker) |
|---|---|---|---|
| Alloy | `grafana/alloy:v1.22.0` | 4318 — OTLP/HTTP, 12345 — UI конвейера | `telemetry_alloy` |
| Loki | `grafana/loki:3.7.11` | 3100 | `telemetry_loki` |
| Prometheus | `prom/prometheus:v3.16.0` | 9090 | `telemetry_prometheus` |
| Tempo | `grafana/tempo:3.1.1` | 3200 — запросы Grafana (OTLP принимает только от Alloy внутри сети) | `telemetry_tempo` |
| door (D-074) | `nginx:1.29-alpine` | 8891 — публичные страницы, как их видит гость | нет |
| funnel (D-074) | `tailscale/tailscale:stable` | нет, соединяется сам | `telemetry_funnel` — вход в Tailscale |

Наружу порты не публикуются. Логина нет ни у одного сервиса, поэтому только loopback.

## Публичные страницы в интернете (D-074)

```
гость ──► https://monitors.<сеть>.ts.net ──► funnel ──► door (nginx: список адресов, кеш 30 с) ──► Grafana :8890
                                                          └─ строка о посещении ──► Alloy ──► Loki ──► «Гости»
```

- Адрес: https://monitors.tail2988b6.ts.net (с 30.12.2026).
- Вход в Tailscale (первый раз, если вход слетел или том удалён). Сам `funnel` ждёт входа 60 секунд и перезапускается с
  новой ссылкой, открыть её не успеть. Поэтому вход идёт через временный контейнер на том же томе:

  ```powershell
  docker compose -f stack/compose.yaml stop funnel
  docker run -d --name funnel-login --network collection-observability_default -v telemetry_funnel:/var/lib/tailscale `
    --entrypoint tailscaled <образ funnel из compose.yaml> --tun=userspace-networking --statedir=/var/lib/tailscale
  docker exec -d funnel-login tailscale up --hostname=monitors --accept-dns=false
  docker exec funnel-login tailscale status --json   # AuthURL: ссылка, её открывает владелец
  docker rm -f funnel-login                          # после входа
  docker compose -f stack/compose.yaml start funnel
  ```

  В сети Tailscale должны быть разрешены HTTPS и Funnel.
- Проверка: `python -X utf8 -B earnings/fl-parsing/grafana-demo/visual/door.py http://127.0.0.1:8891`, затем то же с
  адресом в интернете. Она же проходит в CI.
- Выключить: `docker compose -f stack/compose.yaml stop funnel`; включить снова — `start funnel`.
- Публичные дашборды включает `publish.py` (его зовёт деплой). IP гостей хранятся с логами, 90 дней.

## Запуск и остановка

Из корня репозитория:

```powershell
docker compose -f stack/compose.yaml up -d
docker compose -f stack/compose.yaml ps
docker compose -f stack/compose.yaml down
```

- `restart: unless-stopped`: после входа в Windows стек поднимает сам Docker Desktop (ключ HKCU Run
  «Docker Desktop»). startup/runner.py стек не запускает.
- `down` останавливает и удаляет контейнеры, тома с данными остаются. `down -v` удаляет и данные:
  только по явному решению пользователя.
- Готовность: Alloy `/-/ready` :12345, Loki `/ready` :3100 (после старта около 30 с отвечает 503, замер
  07.12), Prometheus `/-/ready` :9090, Tempo `/ready` :3200.
- Конфиг Compose меняется только встроенным текстом, а Compose такой текст за изменение контейнера не
  считает: после правки конфига сервиса — `docker compose -f stack/compose.yaml up -d --force-recreate <сервис>`.
- `pull_policy: never`: Compose образы не скачивает. Образы скачиваются заранее по дайджесту, отдельным
  решением; без них `up` останавливается с ошибкой.

## Где что лежит и почему переименование папки ничего не ломает

- Все конфиги встроены в `compose.yaml` (`configs.<имя>.content`). Compose копирует их в контейнер при
  создании, поэтому ни один контейнер не ссылается на путь хоста. Bind mount каталога репозитория
  сломался бы после переименования папки (`web-monitors` → `telemetry`, D-043): Docker при перезапуске искал бы старый путь.
- Данные — в именованных томах `telemetry_*` на диске Docker Desktop
  (`D:\coding-agents\tools\docker-data\disk\docker_data.vhdx`, проверено 07.12). Имена томов не зависят
  от папки и от имени проекта: они заданы в файле явно. Проект — `collection-observability`, по имени
  репозитория (D-070); тома сохранили имена прежнего проекта `telemetry`.
- После переименования папки достаточно `docker compose -f stack/compose.yaml up -d` из нового пути:
  проект, тома и контейнеры те же.

## Сроки хранения (D-059)

Весь стек держит не больше 5 ГБ. Данные стареют с разной скоростью, поэтому сроки разные. Замер 08.12.2026:
метрики около 125 МБ в сутки, трассы около 190 МБ, логи 0,5 МБ, Grafana 40 МБ.

- Трассы (Tempo) — 3 дня, около 0,6 ГБ: каждая страница в подробностях, нужна для того, что было сегодня.
  `backend_worker.compaction.block_retention` и такая же копия у планировщика
  (`backend_scheduler.provider.compaction.compaction.block_retention`, по умолчанию 14 дней): обе 72h. В
  Tempo 3 нет compactor: сжатие и удаление делает backend worker. Режим одного процесса (`-target=all`)
  работает без Kafka.
- Метрики (Prometheus) — 30 дней, но не больше 3 ГБ: сначала уходят самые старые блоки. Счёт и время,
  чтобы сравнить с прошлой неделей и месяцем. `storage.tsdb.retention.time/size` в конфиге; флаги
  `--storage.tsdb.retention.*` в 3.16 помечены устаревшими (`prometheus --help`), поэтому не используются.
- Логи (Loki) — 90 дней: только то, что читает человек (ошибки, паузы шлюза, брошенные страницы), меньше
  1 МБ в сутки. `limits_config.retention_period: 2160h`, удаляет compactor (`retention_enabled`).
- Grafana — свои логи 7 дней (ротация по умолчанию), `grafana.db` десятки МБ.
- Жёсткий потолок есть только у Prometheus. Трассы и логи ограничены сроком: если сборщиков или трасс
  станет больше (Trends, шлюз), пересчитать по `docker system df -v`.

## Что приходило из kit/track.py (снят в D-042)

Сборщики, запущенные до D-042, держат kit в памяти и шлют так, пока не перезапустятся; после этого их
телеметрия появится, только когда владельцы переведут их на OpenTelemetry по навыку. Формат kit:

- Ресурс: `service.name` = проект, `service.namespace` = `coding-agents`, `service.instance.id` =
  producer (один на процесс), `host.name`, `process.pid`.
- Loki: индексные метки только `service_name` и `service_namespace` — один поток на проект. Остальное
  (процесс, работник, шаг, `values_*`) — structured metadata, по ним фильтрует Logs Drilldown.
  Уровень — из `severityText`: `failed` → ERROR, `waiting` → WARN, остальное INFO. Пульсы в Loki не идут.
  Тело записи — читаемая строка «работник · шаг или событие · URL · HTTP · время · ошибка · числа», словари
  и списки в атрибутах обрезаны до 200 символов (D-039).
- Крупные ответы Loki: gRPC-сервер Loki 3.7.11 по умолчанию принимает и отдаёт до 4 МиБ, а querier
  передаёт frontend весь результат одним сообщением. 5000 записей Upwork (15 МБ) не проходили, запрос
  кончался 504 через 60 с. `server.grpc_server_max_recv/send_msg_size` подняты до 100 МиБ — столько
  по умолчанию у клиентов frontend, querier и scheduler (`loki -help`, `/config`), их не трогали (D-039).
- Prometheus: `job` = `coding-agents/<проект>`, `instance` = producer, плюс `service_name`. Числа из
  `values` — gauge `values_<ключ>{worker}`; `done`/`total` шага — `step_done`/`step_planned`; пульс —
  `process_up`, `delivery_dropped{channel}` и `delivery_pending{channel}` (bus, otlp).

## Задержка событие → Grafana

Из чего складывается путь данных; всё проверено по документации установленных версий:

| Звено | Значение |
|---|---|
| пачка в программе | у kit было до 1 с; у SDK OpenTelemetry — `OTEL_BSP_SCHEDULE_DELAY` и `OTEL_BLRP_SCHEDULE_DELAY` (навык ставит 1 с) |
| `otelcol.processor.batch` Alloy | `timeout = "200ms"` (умолчание v1.22, записано явно) |
| экспортёр `otelcol.exporter.otlphttp` | отправляет сразу; своя пачка выключена по умолчанию |
| Loki | запись видна запросу из ingester сразу (`query_ingesters_within` 3h) |
| Prometheus | образец виден запросу из head сразу после приёма |

Grafana с обновлением раз в 5 с покажет запись на следующем обновлении, то есть добавит до 5 с.
Замер 07.12 (скриптом `stack/measure_latency.py` через kit; он снят вместе с kit в D-042), 20 одиночных событий: Loki — медиана 1,12 с, p90 1,23 с, максимум 1,25 с; Prometheus —
медиана 1,14 с, p90 1,20 с, максимум 1,25 с. Почти всё время — ожидание пачки kit (1 с): одиночная
запись ждёт её целиком. На дашборде с обновлением раз в 5 с запись появится через 1,1–6,3 с, в среднем
около 3,6 с. Чтобы и худший случай был не больше 5 с, обновление дашборда должно быть не реже раза в 3 с.

## Проверки

```powershell
python -X utf8 -B -m unittest discover -s stack -p test_stack.py
python -X utf8 -B stack/check_configs.py
```

- `test_stack.py` — форма `docker compose config`: дайджесты, только 127.0.0.1, тома без путей хоста,
  сроки хранения, настройки OTLP и Drilldown. Контейнеры не запускает.
- `check_configs.py` — сверяет дайджесты скачанных образов и даёт каждому образу проверить свой
  конфиг: `loki -verify-config`, `alloy validate`, `promtool check config`. Запускает только
  одноразовые контейнеры без сети.
