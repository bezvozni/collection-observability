# Деплой: прод только из `main`

Правило карусели v2026-12-09e «Прод только из `main`» (bezvozni/agentic-carousel#64), issue #5,
решение [D-068](../coordination/DECISIONS.md#d-068). Прод — стек Docker (Alloy, Loki, Prometheus, Tempo)
и Grafana :8890 — работает из копии запуска, detached на коммите из `origin/main`. Ветки `prod` нет,
автодеплоя нет: деплой запускает Ars или агент по его просьбе.

| Что | Где |
|---|---|
| Основная копия: в ней не работают, только обновляют | `D:/coding-agents/telemetry`, после переключения — `D:/coding-agents/collection-observability` (шаг 7) |
| Копия запуска: из неё работают стек и Grafana, агенты в ней не правят | `D:/coding-agents/collection-observability.run/prod` |
| Вне кода: `deploy.json`, журнал `deploy.jsonl`, состояние Grafana и автозапуска (issue #6) | `D:/coding-agents/collection-observability.data/` |
| Имена копий — по репозиторию `collection-observability` (правило `<репо>.run/prod`), а не по старому имени папки | |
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

| Крючок | Команда | Что делает |
|---|---|---|
| `install` | `stack_hooks.py check` | `build.py --check` и все наборы тестов на Python этого ПК, до перезапуска |
| `restart` | `stack_hooks.py restart` | `docker compose up -d`; `--force-recreate`, если изменился `stack/compose.yaml` (встроенные конфиги Compose за изменение не считает); `manage.py stop` и `start`, если изменились `grafana.ini`, `provisioning/` или `manage.py`. Тот же SHA ещё раз — полный перезапуск |
| `health` | `stack_hooks.py health` | Grafana `/api/health` (`database: ok`), Loki `/ready`, Prometheus `/-/ready`, Tempo `/ready`, Alloy `/-/ready`; 6 попыток через 10 с |

Дашборды Grafana перечитывает сама каждые 10 с (`provisioning/dashboards/monitors.yaml`), перезапуск
для них не нужен. `service.version` = SHA крючки получают в `OTEL_RESOURCE_ATTRIBUTES`; свои программы
стека телеметрию не шлют, поэтому атрибут здесь никуда не уходит.

## Проверка «данные вне кода», 09.12.2026

| Часть | Вне папки кода | Факт |
|---|---|---|
| Стек Docker | да | именованные тома на диске Docker, конфиги встроены в `compose.yaml`, имя проекта задано (`name: telemetry`): смена папки их не трогает |
| Grafana | нет | `earnings/fl-parsing/grafana-demo/state/`: runtime, `data/` (grafana.db), `plugins/`, `logs/`, `databases/`, пароль, `process.json` |
| Пути Grafana | нет | `grafana.ini` (6 путей) и `provisioning/dashboards/monitors.yaml` указывают на `D:/coding-agents/telemetry` |
| Автозапуск | нет | `startup/state/`, `startup/logs/`; ключ HKCU Run «CodingAgents Telemetry» запускает `D:/coding-agents/telemetry/startup/runner.py` |

Поэтому переключению предшествует issue #6 (PR #8, D-069): корень состояния `D:/coding-agents/collection-observability.data/`
(`grafana/`, `startup/`), пути Grafana — аргументами `cfg:` из `manage.py`, провижининг и главная — из копии,
из которой запущена Grafana. Перенос прежнего состояния — `startup/move_state.py`.

## Переключение на копию запуска (один раз, после «да» Ars)

Статус на 09.12.2026: подготовлено, не переключено. Стек и Grafana работают из основной копии на
`aaf024c` — это SHA для отката, если переключение не удастся.

0. Условия: слиты PR #7 и PR #8 (#8 — прямо перед переключением: подтянутая основная копия ищет состояние уже
   вне кода), основная копия чистая и подтянута (`git pull --ff-only`). Записать
   `git -C D:/coding-agents/telemetry rev-parse HEAD` — SHA для отката.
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
7. Переименовать основную копию по репозиторию, когда из неё ничего не запущено (после шагов 4–6)
   и в ней нет открытых сессий Claude и Codex: их рабочая папка пропадёт. Из обычного терминала:
   `Rename-Item D:\coding-agents\telemetry collection-observability`, то же для `telemetry.wt`, если там остались
   worktree, затем `git -C D:/coding-agents/collection-observability worktree repair`: он чинит ссылки worktree и
   копии запуска. В `collection-observability.data/deploy.json` поле `repo` → `D:/coding-agents/collection-observability`.
   Пути в `AGENTS.md`, `README.md`, навыке `telemetry` (и его копиях в `~/.claude/skills`,
   `~/.codex/skills`) и в `D:/coding-agents/AGENTS.md` — отдельным PR. Удалять и клонировать заново
   нельзя: копия запуска — worktree этого `.git`, без него она отвалится; в `.git` же локальный хук
   pre-push и личность git репозитория.

Откат переключения: после #6 состояние не зависит от копии кода, поэтому вернуть запуск в основную копию:
`docker compose -f D:/coding-agents/telemetry/stack/compose.yaml up -d --force-recreate`, Grafana —
`manage.py stop` в копии запуска и `manage.py start` в основной, прежнее значение HKCU Run.
