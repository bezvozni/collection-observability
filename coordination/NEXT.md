# Точка продолжения · 29.12.2026

Читать после AGENTS.md. Открытая работа — [issues на GitHub](https://github.com/bezvozni/collection-observability/issues);
здесь — карта, проверки, передачи владельцам и грабли, которых нет в issue. Решения — в
[DECISIONS.md](DECISIONS.md), страницы — в [DASHBOARDS.md](../DASHBOARDS.md).

## Где что на ПК

| Что | Где |
|---|---|
| Основная копия кода | `D:/coding-agents/telemetry`, всегда на `main`; в ней не правят, только обновляют |
| Правка | worktree `D:/coding-agents/telemetry.wt/<агент>-<issue>` от `origin/main`, ветка `<агент>/<issue>-<суть>` |
| Прод: Grafana :8890, стек, автозапуск | копия запуска `D:/coding-agents/collection-observability.run/prod`, detached на коммите из `main` (D-068) |
| Состояние | `D:/coding-agents/collection-observability.data` (D-069): `deploy.json` и журнал `deploy.jsonl`, `grafana/` (база, плагины, логи, снимки баз в `databases/`), `startup/logs/startup.jsonl` |
| Стек в Docker | проект Compose `collection-observability`, тома прежние `telemetry_*` (D-070) |
| Базы сборщиков, только чтение | пути — в `earnings/fl-parsing/grafana-demo/provisioning/datasources/sqlite.yaml` |

## Проверить и выкатить

- Тесты — блок «Проверки» в [README.md](../README.md); CI гоняет их на каждом PR, браузер снимает все страницы.
- Что сейчас в проде: последняя строка `deploy.jsonl` или `git -C D:/coding-agents/collection-observability.run/prod log -1`.
- Выкатить коммит из `main` — [scripts/README.md](../scripts/README.md). Слияние в `main` ничего не выкатывает;
  переключение и откат прода — вопрос Ars.

## Передать владельцам (через Ars)

По правилу «Чужая работа — через Ars»: готовый промпт владельцу, сами не правим.

- **Сборщик Google Trends** (репозиторий google-trends): гистограммы `trends_query_duration_seconds` и
  `trends_turn_duration_seconds` с границами в миллисекундах (5 … 10000) при единице «секунды». Нужны
  секунды, например 0.05 … 128. Проверено 29.12.2026 по меткам `le` в Prometheus. У fl-curiosity
  `parser_task_duration_seconds` границы уже в секундах (0.05 … 128).

## Грабли

- Бот-проверяющий (`github_bot.py merge`) не сливает PR, если на его коммите есть хоть один незелёный
  прогон, даже устаревший. Проверка «Carousel core rules» читает описание PR из события, перезапуск её не
  чинит: строку правил в описании обновлять до пуша. Бот-автор не одобряет свой PR. Читать статусы бот не
  умеет, анонимный API GitHub — 60 запросов в час на весь ПК; слит ли PR, видно по `git fetch`.
- Запись в HKCU из инструментов приложения Claude до Windows не доходит. Автозапуск (HKCU Run
  «CodingAgents Telemetry» → `runner.py` копии запуска) читать и менять только из терминала; прежнее
  значение и команда возврата — `run-key-before-switch.txt` в каталоге состояния.
- Запросы к базам сборщиков проверять на снимке в `databases/`, а не на живых базах: схема меняется
  (AGENTS.md, «Границы»).

## Закрытые чаты

29.12.2026 закрыты два чата Claude Code (#35); всё нужное из них — здесь, в DECISIONS.md и в issue:

- «1 Телеметрия: публикация, правила, деплой» (сессия `e720b619-ebcc-433c-acd2-9b078e3fd01a`, 08–10.12):
  рефакторинг генератора (D-064, D-065), публикация (D-066), правила карусели (D-067), прод из копии запуска
  и состояние вне кода (D-068…D-070). Хвосты — #2 (PR #4) и #36.
- «2 Grafana: сборщики, базы, Trends» (сессия `92837f37-81d7-40c1-b813-b183aa760fde`, 06.12–29.12):
  страницы сборщиков и баз (D-057…D-063), ревью PR #4, #7, #8, #15, #16. Хвосты — #37…#41.

Не перенесено в issue, с причиной:

- Шаг `docker compose -p telemetry down` в scripts/README.md (#17, PR #18) устарел: переход на проект
  `collection-observability` сделан деплоем 549ce7d 14.12.2026, старого проекта нет (`docker compose ls`).
- Проверка контраста axe-core (08.12) уже сделана: её выполняет браузерная проверка CI
  (`earnings/fl-parsing/grafana-demo/visual/check.py`, D-072, D-073).
- Ошибки экспорта телеметрии у сборщиков fl-curiosity 08.12 («Failed to export … due to timeout»):
  разобраны тогда же, Alloy ничего не отверг; если повторятся — таймаут экспорта у владельца.
