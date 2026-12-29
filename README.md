# Наблюдение за сбором данных

[![Тесты](https://github.com/bezvozni/collection-observability/actions/workflows/tests.yml/badge.svg)](https://github.com/bezvozni/collection-observability/actions/workflows/tests.yml)
[![ADR: 74](https://img.shields.io/badge/ADR-74-blue)](coordination/DECISIONS.md)

Показывает пользователю, что делает сбор данных проекта заработка: сборщики площадок Fiverr, Upwork,
Freelancehunt и Google Trends, их базы и шлюз запросов. Рабочий прототип одного ПК под Windows: код в
`D:/coding-agents/telemetry` (до 07.12.2026 — `web-monitors`, D-043), состояние Grafana и автозапуска —
вне кода, в `D:/coding-agents/collection-observability.data` ([D-069](coordination/DECISIONS.md#d-069)).
Лицензия — [MIT](LICENSE).

Агенту: сначала [AGENTS.md](AGENTS.md), затем точка продолжения [coordination/NEXT.md](coordination/NEXT.md) — где
что на ПК, как проверить и выкатить, грабли; открытая работа — [issues](https://github.com/bezvozni/collection-observability/issues).

- [Grafana](earnings/fl-parsing/grafana-demo/README.md) :8890 — единственный интерфейс наблюдения.
  Главная «Сейчас»: по колонке на площадку — события сборщиков, их работники и что пишется в базу,
  раз в 5 с (D-040). Для телефона — свои страницы, `/d/m-now?kiosk` (D-072). Для интернета — публичные страницы только для просмотра и журнал «Гости» (D-074). «Сбор»: идёт ли сбор по
  базам площадок и алерты (D-034). «Базы»: новые и изменённые записи. Logs и Metrics Drilldown показывают всю телеметрию стека по сервисам (D-038).
- [Стек телеметрии](stack/README.md) Alloy + Loki + Prometheus + Tempo в Docker (проект Compose
  `collection-observability`, D-070), OTLP на `127.0.0.1:4318` (D-036, D-046).
- [Навык telemetry](skills/telemetry/SKILL.md): как телеметрировать свою программу на OpenTelemetry —
  трассы, метрики, логи и проверка в стеке; копии в `~/.claude/skills` и `~/.codex/skills` (D-041).
- [Карта страниц Grafana](DASHBOARDS.md): обзор, шлюз (статус, запросы, капча, маршруты, модели),
  Trends, Fiverr, Upwork, FH, затем их базы; строятся, когда приходят данные (D-044).
- [Автозапуск](startup/README.md) Grafana при входе в Windows по [registry.json](registry.json).
- [Деплой](scripts/README.md): прод из копии запуска `collection-observability.run/prod` на коммите из `main`,
  `scripts/deploy.py` с проверкой живости стека и откатом на прежний SHA (D-068).
- Производители данных остаются в своих проектах; здесь нет их кода, управляющих API и учётных данных.

Сняты (код и история — в Git до своих коммитов): монитор VPN Hub :8878 (D-035), итог парсеров :8883
(D-037), шина событий (Mercure, :8880, :8891) с общей страницей, её история `events.sqlite` и
`kit/track.py` (D-042).

Проверки из этого корня:

```powershell
python -X utf8 -B -m unittest discover -s stack -p test_stack.py
python -X utf8 -B -m unittest discover -s startup -p test_startup.py
python -X utf8 -B -m unittest discover -s earnings/fl-parsing/grafana-demo -p test_build.py
python -X utf8 -B -m unittest discover -s scripts -p "test_*.py"
python -X utf8 -B -m unittest test_readme
python -X utf8 -B earnings/fl-parsing/grafana-demo/verify.py
```

Наборы идут на общем Python 3.11 без внешних пакетов. test_stack.py вызывает `docker compose config`
(без docker CLI пропускается); образы стека проверяют свои конфиги через
`python -X utf8 -B stack/check_configs.py`. verify.py проверяет запущенную Grafana. Те же наборы,
кроме verify.py, при каждом пуше гоняет GitHub Actions (`.github/workflows/tests.yml`, Windows) — значок
«Тесты». Значок ADR — число записей в `coordination/DECISIONS.md`; test_readme.py следит, чтобы оно
совпадало: добавив решение, увеличить число в значке. Все страницы, для ПК и для телефона, там же проверяет настоящий
браузер (`visual/check.py`, Linux и Docker, D-072, D-073, D-074); снимки экрана, у изменённых страниц «было — стало», —
в артефакте `screenshots` запуска.

## История и восстановление

Публичная история начинается с одного коммита — состояния на 09.12.2026 (D-066). Прежняя локальная
история с 22.11.2026 закрыта: в ней личные данные. Хеши коммитов в решениях до D-066 относятся к ней.
Порядок работы Codex и Claude Code — в [AGENTS.md](AGENTS.md), существенные решения — в
[coordination/DECISIONS.md](coordination/DECISIONS.md). Поиск связанных коммитов:
`git log --all --grep="^Decision: D-066$" --oneline`.

Git хранит исходники, тесты и документацию. State, логи, ключи и бинарники остаются вне Git. Это не
полная резервная копия: Grafana и её плагины восстанавливаются по `DOWNLOAD.json` своей папки, образы
стека — по дайджестам в `stack/compose.yaml`, данные Loki и Prometheus живут в томах Docker.
