# OpenTelemetry для Python: установка, запуск, образцы, тесты

Проверено по документации opentelemetry.io и исходникам opentelemetry-python 07.12.2026; актуальные
версии тогда: SDK 1.46.1, инструментации 0.67b1 (версии пакетов contrib идут парой с SDK). Перед
использованием сверить с установленной версией: `python -c "import opentelemetry.sdk; ..."` или
`pip show`.

## Установка (только после «да» пользователя)

```powershell
python -m pip install opentelemetry-distro opentelemetry-exporter-otlp
opentelemetry-bootstrap            # перечислит инструментации под установленные библиотеки
opentelemetry-bootstrap -a install # поставит их
```

Закрепить версии в requirements репозитория. Готовые инструментации под библиотеки наших проектов:

| Библиотека | Пакет |
|---|---|
| `urllib.request` | `opentelemetry-instrumentation-urllib` |
| `requests` | `opentelemetry-instrumentation-requests` |
| `aiohttp` клиент / сервер | `opentelemetry-instrumentation-aiohttp-client` / `-aiohttp-server` |
| `sqlite3` | `opentelemetry-instrumentation-sqlite3` |
| `threading` | `opentelemetry-instrumentation-threading` |
| `asyncio` | `opentelemetry-instrumentation-asyncio` |
| `logging` | `opentelemetry-instrumentation-logging` |
| `curl_cffi` | готовой нет — span вида CLIENT вручную (ниже) |

## Запуск без правки кода

```powershell
$env:OTEL_SERVICE_NAME = "parser-fiverr"
$env:OTEL_RESOURCE_ATTRIBUTES = "service.namespace=coding-agents,deployment.environment.name=prod"
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://127.0.0.1:4318"
$env:OTEL_EXPORTER_OTLP_PROTOCOL = "http/protobuf"
$env:OTEL_BSP_SCHEDULE_DELAY = "1000"
$env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
$env:OTEL_SEMCONV_STABILITY_OPT_IN = "http,database"
opentelemetry-instrument python -m package.module --args
```

Если программу запускает планировщик или свой runner, переменные и `opentelemetry-instrument` ставятся
туда. Отключить отдельные инструментации: `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=имя,имя`.
Выключить всё: `OTEL_SDK_DISABLED=true`.

## Настройка в коде (если команду запуска не поменять)

Вызвать один раз в точке входа, до создания соединений, потоков и пулов. Имена классов инструментаций
сверить с установленными пакетами (`ThreadingInstrumentor` проверен; остальные по образцу
`<Lib>Instrumentor` из `opentelemetry.instrumentation.<lib>`).

```python
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.threading import ThreadingInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


def setup_telemetry():
    # Resource.create добавляет OTEL_SERVICE_NAME и OTEL_RESOURCE_ATTRIBUTES из окружения.
    resource = Resource.create()
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)
    reader = PeriodicExportingMetricReader(OTLPMetricExporter())
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
    ThreadingInstrumentor().instrument()
    # + инструментации остальных используемых библиотек, например URLLib / SQLite3
```

Экспортёры читают адрес и интервалы из тех же `OTEL_*` переменных. Логи проще отдать
`opentelemetry-instrument`; вручную — `LoggerProvider` и `LoggingHandler` из `opentelemetry.sdk._logs`
(модуль с подчёркиванием: API логов ещё не объявлен стабильным).

## Единица работы с шагами

```python
import time
from opentelemetry import metrics, trace

tracer = trace.get_tracer("fl_curiosity.fiverr")
meter = metrics.get_meter("fl_curiosity.fiverr")
TASKS = meter.create_counter("parser.tasks", unit="{task}", description="Задания по исходу")
TASK_TIME = meter.create_histogram("parser.task.duration", unit="s", description="Длительность задания")


def run_task(task):
    labels = {"parser.platform": "fiverr", "parser.task.kind": task.kind}
    attributes = {**labels, "parser.task.id": task.id, "url.full": task.public_url}
    started = time.monotonic()
    outcome = "failed"  # если вылетит исключение, span сам получит ERROR и запись исключения
    with tracer.start_as_current_span("collect page", attributes=attributes) as span:
        try:
            body = fetch(task.url)  # HTTP-span создаст автоинструментация
            with tracer.start_as_current_span("parse page"):
                records = parse(body)
            with tracer.start_as_current_span("save records") as save:
                store(records)  # SQL-spans создаст автоинструментация sqlite3
                save.set_attribute("parser.records", len(records))
            outcome = "done"
        except PageUnavailable:
            outcome = "unavailable"  # ожидаемый исход, не ошибка
        finally:
            span.set_attribute("parser.outcome", outcome)
            TASKS.add(1, {**labels, "parser.outcome": outcome})
            TASK_TIME.record(time.monotonic() - started, {**labels, "parser.outcome": outcome})
```

## Обработанный сбой и ожидание

```python
from opentelemetry.trace import Status, StatusCode

try:
    answer = gateway.call(...)
except GatewayBusy as error:
    span = trace.get_current_span()
    span.set_attribute("error.type", "GatewayBusy")
    span.set_status(Status(StatusCode.ERROR, "gateway busy"))
    with tracer.start_as_current_span(
        "wait gateway",
        attributes={"parser.wait.reason": "gateway_busy", "parser.wait.seconds": error.retry_after},
    ):
        time.sleep(error.retry_after)
```

## Текущее состояние: наблюдаемый gauge

```python
from opentelemetry.metrics import CallbackOptions, Observation


def queue_sizes(options: CallbackOptions):
    # Быстрое чтение без долгих блокировок: callback вызывается при каждой отправке метрик.
    for status, count in read_queue_counts():
        yield Observation(count, {"parser.platform": "fiverr", "parser.queue.status": status})


meter.create_observable_gauge("parser.queue.size", callbacks=[queue_sizes], unit="{task}")
```

Также есть `create_up_down_counter`, `create_observable_counter`, `create_observable_up_down_counter`.

## Библиотека без инструментации (curl_cffi) — span CLIENT вручную

```python
from opentelemetry.propagate import inject
from opentelemetry.trace import SpanKind, Status, StatusCode

with tracer.start_as_current_span(
    "GET",
    kind=SpanKind.CLIENT,
    attributes={"http.request.method": "GET", "url.full": public_url, "server.address": host},
) as span:
    headers = {}
    inject(headers)  # traceparent — нужен, если вызываем свой сервис
    response = session.get(url, headers=headers)
    span.set_attribute("http.response.status_code", response.status_code)
    if response.status_code >= 400:
        span.set_attribute("error.type", str(response.status_code))
        span.set_status(Status(StatusCode.ERROR))
```

## Контекст в подпроцесс или через свою очередь

```python
import os
from opentelemetry.propagate import extract, inject

carrier = {}
inject(carrier)
child_env = {**os.environ, "TRACEPARENT": carrier.get("traceparent", "")}

# в дочернем процессе или у потребителя очереди:
context = extract({"traceparent": os.environ.get("TRACEPARENT", "")})
with tracer.start_as_current_span("process item", context=context):
    ...
```

## Тесты без сети

`trace.set_tracer_provider` в процессе ставится один раз, поэтому в тестах провайдер свой, а код берёт
трассировщик так, чтобы тест мог его подменить (параметр, фабрика или один провайдер на всю сессию
тестов).

```python
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
tracer = provider.get_tracer("test")

run_task_with(tracer, fake_task)

spans = exporter.get_finished_spans()
names = [span.name for span in spans]
assert names == ["parse page", "save records", "collect page"]  # дочерние заканчиваются раньше
task_span = spans[-1]
assert task_span.attributes["parser.outcome"] == "done"
assert all(span.parent.span_id == task_span.context.span_id for span in spans[:-1])
```

Метрики: `InMemoryMetricReader` из `opentelemetry.sdk.metrics.export`,
`MeterProvider(metric_readers=[reader])`; метод чтения данных сверить с установленной версией
(обычно `reader.get_metrics_data()`). Проверять имена, атрибуты и значения, а не формат экспорта.
