# Деплой: прод только из `main`

Правило карусели «Деплой и прод» (carousel-core-rules v2026-12-09i, bezvozni/agentic-carousel#64), issue #5,
решение [D-068](../coordination/DECISIONS.md#d-068). Прод — стек Docker (Alloy, Loki, Prometheus, Tempo)
и Grafana :8890 — работает из копии запуска, detached на коммите из `origin/main`. Ветки `prod` нет,
автодеплоя нет: деплой запускает Ars или агент по его просьбе.

| Что | Где |
|---|---|
| Основная копия: в ней не работают, только обновляют | `D:/coding-agents/telemetry`: не переименовывается, на этот путь ссылаются общий `AGENTS.md`, навык `telemetry` и другие проекты |
| Копия запуска: из неё работают стек и Grafana, агенты в ней не правят | `D:/coding-agents/collection-observability.run/prod` |
| Вне кода: `deploy.json`, журнал `deploy.jsonl`, состояние Grafana и автозапуска (issue #6) | `D:/coding-agents/collection-observability.data/` |
| Копия запуска и данные названы по репозиторию `collection-observability` (правило `<репо>.run/prod`) | |
| Данные стека: тома `telemetry_alloy`, `telemetry_loki`, `telemetry_prometheus`, `telemetry_tempo` | диск Docker |

## Команды

`deploy.py` — дословная копия шаблона карусели (`github-workflow/templates/deploy`), `test_deploy.py` —
его тесты. Своё у проекта — крючки [stack_hooks.py](stack_hooks.py) и [deploy.example.json](deploy.example.json).

```powershell
python scripts/deploy.py --config D:/coding-agents/collection-observability.data/deploy.json --dry-run   # только проверки
python scripts/deploy.py --config D:/coding-agents/collection-observability.data/deploy.json             # origin/main
python scripts/deploy.py --config D:/coding-agents/collection-observability.data/deploy.json --sha SHA   # откат на коммит из main
```

Откат: деплой прежнего SHA из `main` (он в журнале, поле `previous`), затем revert плохого коммита в
`main` через PR. Отказ до изменений (код 2): копия грязная, на ветке или коммит не из `origin/main`.

Разовый шаг перед первым деплоем с [D-070](../coordination/DECISIONS.md#d-070) (#16: проект Compose
`collection-observability` вместо `telemetry`): сначала `docker compose -p telemetry down` — без `-v`, иначе
Docker удалит тома `telemetry_*` с логами, метриками и трассами. Без этого шага новые контейнеры не займут
порты старых, и деплой остановится на `restart failed` (данные целы, старый стек продолжает работать). Приём
OTLP прерывается от `down` до конца деплоя, около минуты. Откат: `docker compose -p collection-observability
down` (тоже без `-v`) и деплой прежнего SHA.

| Крючок | Команда | Что делает |
|---|---|---|
| `install` | `stack_hooks.py check` | `build.py --check` и все наборы тестов на Python этого ПК, до перезапуска |
| `restart` | `stack_hooks.py restart` | `docker compose up -d`; `--force-recreate`, если изменился `stack/compose.yaml` (встроенные конфиги Compose за изменение не считает); `manage.py stop` и `start`, если изменились `grafana.ini`, `provisioning/` или `manage.py`. Тот же SHA ещё раз — полный перезапуск |
| `health` | `stack_hooks.py health` | Grafana `/api/health` (`database: ok`), Loki `/ready`, Prometheus `/-/ready`, Tempo `/ready`, Alloy `/-/ready`; 6 попыток через 10 с |

Дашборды Grafana перечитывает сама каждые 10 с (`provisioning/dashboards/monitors.yaml`), перезапуск
для них не нужен. `service.version` = SHA крючки получают в `OTEL_RESOURCE_ATTRIBUTES`; свои программы
стека телеметрию не шлют, поэтому атрибут здесь никуда не уходит.

## Grafana по локальной сети (D-071)

Grafana слушает все адреса, а пускает её одно правило брандмауэра Windows: порт 8890 только из локальной подсети
и только по Wi-Fi. Ставится один раз, из PowerShell администратора:

```powershell
New-NetFirewallRule -DisplayName "Grafana 8890 (LAN only, D-071)" -Direction Inbound -Action Allow -Protocol TCP `
  -LocalPort 8890 -Profile Public -RemoteAddress LocalSubnet -InterfaceType Wireless `
  -Program (Get-Process grafana).Path  # Grafana 13 on Windows runs as grafana.exe ("grafana server")
```

Откат: `Remove-NetFirewallRule -DisplayName "Grafana 8890 (LAN only, D-071)"`. Адрес для телефона — IPv4 адаптера
Wi-Fi (`ipconfig`), он меняется со сменой сети: `http://<адрес>:8890/`.

## Проверка «данные вне кода», 09.12.2026

| Часть | Вне папки кода | Факт |
|---|---|---|
| Стек Docker | да | именованные тома на диске Docker, конфиги встроены в `compose.yaml`, имя проекта задано (`name: collection-observability`, D-070), имена томов — явно: смена папки их не трогает |
| Grafana | нет | `earnings/fl-parsing/grafana-demo/state/`: runtime, `data/` (grafana.db), `plugins/`, `logs/`, `databases/`, пароль, `process.json` |
| Пути Grafana | нет | `grafana.ini` (6 путей) и `provisioning/dashboards/monitors.yaml` указывают на `D:/coding-agents/telemetry` |
| Автозапуск | нет | `startup/state/`, `startup/logs/`; ключ HKCU Run «CodingAgents Telemetry» запускает `D:/coding-agents/telemetry/startup/runner.py` |

Поэтому переключению предшествует issue #6 (PR #8, D-069): корень состояния `D:/coding-agents/collection-observability.data/`
(`grafana/`, `startup/`), пути Grafana — аргументами `cfg:` из `manage.py`, провижининг и главная — из копии,
из которой запущена Grafana. Перенос прежнего состояния — `startup/move_state.py`.

## Переключение на копию запуска (один раз, после «да» Ars)

Статус на 10.12.2026: подготовлено, не переключено. Стек и Grafana работают из основной копии на
`3ca7a98` (код стека тот же, что у `aaf024c`, с которого они запущены) — это SHA до переключения.

0. Условия: слиты PR #7 и PR #8. Основную копию до переключения не подтягивать: подтянутая, она после
   перезагрузки ПК не запустит Grafana, пока состояние не перенесено (`manage.py start` отсылает к
   `move_state.py`). В начале переключения: записать `git -C D:/coding-agents/telemetry rev-parse HEAD` — SHA до
   переключения, затем в чистой основной копии `git pull --ff-only`.
1. `scripts/deploy.example.json` → `D:/coding-agents/collection-observability.data/deploy.json`. Из основной копии:
   `python scripts/deploy.py --config D:/coding-agents/collection-observability.data/deploy.json --init` — создаёт
   `collection-observability.run/prod` detached на `origin/main`; `worktrees.py status` показывает её как `RUN`.
2. Остановить Grafana основной копии: `manage.py stop` (дальше Grafana недоступна до шага 4). После #8 он
   находит запись запущенной по-старому Grafana в прежнем `grafana-demo/state`.
3. Перенести состояние из основной копии: `python -X utf8 -B startup/move_state.py` — план (09.12: 16 285 файлов,
   1,85 ГБ Grafana, плюс `startup/state`, `startup/logs` и вывод автозапуска), затем с `--apply` —
   переименование папок на том же диске и сверка файлов и байтов. Пока Grafana отвечает, `--apply` отказывает.
4. Деплой того же SHA: `python D:/coding-agents/collection-observability.run/prod/scripts/deploy.py --config
   D:/coding-agents/collection-observability.data/deploy.json`. Крючок `restart` пересоздаёт контейнеры из копии
   запуска (данные в томах, перерыв в приёме OTLP — секунды) и запускает Grafana из неё; `health`
   ждёт все пять служб.
5. Автозапуск: значение HKCU Run «CodingAgents Telemetry» →
   `D:\coding-agents\tools\python311\pythonw.exe -X utf8 -B D:\coding-agents\collection-observability.run\prod\startup\runner.py`.
   Менять из обычного терминала: из приложения Claude запись в HKCU видит только само приложение.
6. Проверка: `docker compose ls` — конфиг из `collection-observability.run\prod\stack\compose.yaml`; командная строка
   Grafana — `grafana.ini` копии запуска; `verify.py` — все страницы; `worktrees.py status` — `RUN`; в
   основной копии ничего не запущено и не осталось `state/`.
Основная копия остаётся `D:/coding-agents/telemetry` (карусель, 10.12.2026): на этот путь ссылаются общий
`AGENTS.md`, навык `telemetry` и другие проекты. Копия запуска и данные названы по репозиторию, это не мешает.

Откат переключения: после #6 состояние не зависит от копии кода, поэтому вернуть запуск в основную копию:
`docker compose -f D:/coding-agents/telemetry/stack/compose.yaml up -d --force-recreate`, Grafana —
`manage.py stop` в копии запуска и `manage.py start` в основной, прежнее значение HKCU Run.
Если плох сам код #8 — откат к коду до D-069: Grafana остановить, в основной копии
`python -X utf8 -B startup/move_state.py --back`, затем `--back --apply` (состояние возвращается в неё; запускать
только из основной копии), основную копию — на SHA, записанный в шаге 0, и `manage.py start` в ней; затем revert
#8 в `main` через PR. `deploy.py --sha` ниже этого PR не откатывает: до #7 нет `stack_hooks.py`, до #8 состояние
живёт в копии.
