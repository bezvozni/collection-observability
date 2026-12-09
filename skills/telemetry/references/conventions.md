# Соглашения телеметрии проектов coding-agents

Общие для всех репозиториев, чтобы данные разных программ складывались в одну картину в Grafana. Новое
имя внутри своего префикса можно добавить; описать его в документации репозитория и в PR.

## Ресурс (кто прислал)

| Атрибут | Значение | Зачем |
|---|---|---|
| `service.name` | имя программы, kebab-case | группировка в Drilldown; Loki — метка `service_name` |
| `service.namespace` | всегда `coding-agents` | Prometheus — `job="coding-agents/<service.name>"` |
| `deployment.environment.name` | `prod` или `test` | тестовые прогоны не смешиваются с боевыми |
| `service.version` | короткий коммит, если известен | видно, какая версия работала |

**Имя сервиса — одно на процесс или контейнер.** Это то, что человек назовёт программой. Если одна
кодовая база запускается отдельными процессами на разные цели, цель входит в имя. Слои внутри одного
процесса — не отдельные сервисы, а вложенные spans; имя трассировщика — модуль (`fl_curiosity.fiverr`).

Имена, которые ждут дашборды (D-044):

| Программа | `service.name` | Процесс |
|---|---|---|
| шлюз запросов | `request-gateway` | контейнер `gateway`: шлюз, поставщик сессий, `human_emulator` с решателями, сайты — один процесс; модели внутри — spans |
| VPN Hub | `vpn-hub` | контейнер `routes` (`python -m …route_provider.vpn_hub`) с провайдерами geph, hide_me, hola, opera, proton, psiphon, warp |
| сборщик Google Trends | `google-trends-collector` | `queue_worker.py`; другие воркеры репозитория — своё имя с тем же префиксом |
| парсер трёх сайтов | `parser-freelancehunt`, `parser-fiverr`, `parser-upwork` | по процессу на площадку |

Контейнеры `tor` и `tunnels` — не Python: их состояние видно через метрики `vpn-hub` (Tor — провайдер
маршрутов).

## Префиксы своих атрибутов

Сначала стандартные имена OpenTelemetry: `url.full`, `server.address`, `server.port`,
`http.request.method`, `http.response.status_code`, `error.type`. Своё — только под префиксом области:

| Префикс | Начальный набор |
|---|---|
| `parser.` | `parser.platform`, `parser.task.kind`, `parser.task.id`, `parser.task.attempt`, `parser.outcome`, `parser.records`, `parser.wait.reason`, `parser.wait.seconds` |
| `trends.` | `trends.term`, `trends.geo`, `trends.timeframe`, `trends.property`, `trends.provider`, `trends.queue`, `trends.queue.state`, `trends.wait.reason`, `trends.outcome` |
| `gateway.` | `gateway.site`, `gateway.route.provider`, `gateway.route.state`, `gateway.session.state`, `gateway.session.reason`, `gateway.captcha.kind`, `gateway.solver`, `gateway.outcome`, `gateway.cost` |

## Словарь исходов (`*.outcome`)

`done` — сделано; `failed` — сбой операции (и статус ERROR); `unavailable` — объекта нет, это не ошибка;
`skipped` — сознательно пропущено; `retry` — отложено на повтор. Новые значения — только если ни одно
не подходит, и тогда описать.

## Метрики

| Имя | Тип | Единица | Атрибуты |
|---|---|---|---|
| `parser.tasks` | counter | `{task}` | `parser.platform`, `parser.task.kind`, `parser.outcome`, `error.type` |
| `parser.task.duration` | histogram | `s` | `parser.platform`, `parser.task.kind`, `parser.outcome` |
| `parser.records.saved` | counter | `{record}` | `parser.platform`, `parser.task.kind` |
| `parser.queue.size` | observable gauge | `{task}` | `parser.platform`, `parser.queue.status` |
| `parser.waits` | counter | `{wait}` | `parser.platform`, `parser.wait.reason` |
| `parser.wait.duration` | histogram | `s` | `parser.platform`, `parser.wait.reason` |
| `trends.queries` | counter | `{query}` | `trends.provider`, `trends.outcome`, `error.type` |
| `trends.query.duration` | histogram | `s` | `trends.provider`, `trends.outcome` |
| `trends.queue.size` | observable gauge | `{item}` | `trends.queue`, `trends.queue.state` |
| `trends.waits` | counter | `{wait}` | `trends.wait.reason` (`rate_limited`, `route_paused`, `hub_busy`, …) |
| `gateway.requests` | counter | `{request}` | `gateway.site`, `gateway.outcome`, `error.type` (`pool_busy`, `request_failed`, `attempts_exhausted`, …) |
| `gateway.request.duration` | histogram | `s` | `gateway.site`, `gateway.outcome` |
| `gateway.requests.active` | up-down counter | `{request}` | `gateway.site` |
| `gateway.draining` | observable gauge | `1` | — (0 или 1) |
| `gateway.sessions` | observable gauge | `{session}` | `gateway.site`, `gateway.session.state` |
| `gateway.session.changes` | counter | `{session}` | `gateway.site`, `gateway.session.state` (`created`, `replaced`, `ended`), `gateway.session.reason` |
| `gateway.challenges` | counter | `{challenge}` | `gateway.site`, `gateway.captcha.kind` (`cloudflare`, `perimeterx`), `gateway.outcome` |
| `gateway.captcha.solves` | counter | `{solve}` | `gateway.solver`, `gateway.captcha.kind`, `gateway.outcome` |
| `gateway.captcha.solve.duration` | histogram | `s` | `gateway.solver`, `gateway.captcha.kind`, `gateway.outcome` |
| `gateway.captcha.cost` | counter | `USD` | `gateway.solver` |
| `gateway.solver.balance` | observable gauge | `USD` | `gateway.solver` (если решатель отдаёт баланс) |
| `gateway.solver.available` | observable gauge | `1` | `gateway.solver` (0 или 1) |
| `gateway.route.leases` | counter | `{lease}` | `gateway.route.provider`, `gateway.outcome` |
| `gateway.route.lease.duration` | histogram | `s` | `gateway.route.provider` |
| `gateway.route.leases.active` | observable gauge | `{lease}` | `gateway.route.provider` |
| `gateway.route.checks` | counter | `{check}` | `gateway.route.provider`, `gateway.outcome` |
| `gateway.routes` | observable gauge | `{route}` | `gateway.route.provider`, `gateway.route.state` (`configured`, `healthy`, `available`) |
| `gateway.route.ips` | observable gauge | `{ip}` | `gateway.route.provider`, `gateway.route.state` (`healthy`, `available`) |
| `gateway.route.maintenance` | observable gauge | `1` | — (0 или 1) |

Метрики `gateway.route.*` и `gateway.routes` шлёт `vpn-hub`, остальные `gateway.*` — `request-gateway`.

HTTP- и SQL-метрики, которые даёт автоинструментация, не дублировать своими. В Prometheus точки в
именах станут подчёркиваниями, а единица допишется суффиксом; в коде писать как в таблице.

## Что нужно дашбордам (D-044)

Страницы Grafana строятся по таблице метрик выше; без метрики страница пустая. Кроме неё:

- **Живость.** Ресурс с `service.name` даёт в Prometheus `target_info`; «жив» = метрики сервиса
  приходили за последние 2 интервала экспорта. Отдельной метрики «я жив» не нужно.
- **Статус шлюза** читается из observable gauges (`gateway.sessions`, `gateway.routes`,
  `gateway.route.ips`, `gateway.route.maintenance`, `gateway.solver.*`, `gateway.draining`): их
  callback берёт уже имеющееся в памяти состояние, без сетевых вызовов на каждый сбор.
- **Сквозная трасса.** Сборщик вызывает шлюз с заголовком `traceparent` (автоинструментация `requests`
  и `urllib` ставит его сама; для curl_cffi — `inject(headers)`), шлюз продолжает ту же трассу, а
  вызовы в `vpn-hub` — тоже с контекстом. Иначе карта моделей шлюза не связана со сборщиками.
- **Spans моделей шлюза**: SERVER `GET /v1/fetch` (aiohttp) → `session acquire` → `route lease`
  (CLIENT в `vpn-hub`) → `page fetch` (CLIENT) → при защите `challenge solve` с `gateway.captcha.kind` и
  `gateway.solver` → CLIENT к решателю. Имя трассировщика — модуль модели
  (`request_gateway.session_provider.human_emulator`, …).
- **Лента «Сейчас»** — логи с trace context: событие шага одной строкой, без повторов полного состояния.

## Чего не передавать никуда (spans, метрики, логи)

- токены, ключи API, пароли, cookie, заголовки авторизации;
- URL прокси с логином и паролем; адреса с секретами в query — вырезать query или передавать только
  публичную часть;
- тела запросов и ответов, HTML страниц, скриншоты;
- идентификаторы сессий, дающие доступ;
- персональные данные сверх публичного адреса профиля.

Если сомневаешься, не передавай: лучше дописать позже, чем вычищать из хранилища.
