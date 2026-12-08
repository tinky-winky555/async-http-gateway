# async-http-gateway

Асинхронний HTTP-шлюз перед httpbin на FastAPI і httpx: чотири ендпоінти, перетворення відповідей і жодної відповіді 500 через збій upstream.

## Запуск

```sh
docker compose up --build
```

Шлюз слухає `http://localhost:8000`, поруч у compose працює httpbin (`mccutchen/go-httpbin:2.21.0`). Зупинка: Ctrl+C або `docker compose down`.

## Тести

Локально (потрібен Python 3.12):

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
```

В одноразовому контейнері (потрібен лише Docker):

```sh
docker run --rm -v "$PWD":/src -w /src python:3.12-slim sh -c 'pip install -q ".[dev]" && pytest -q && ruff check .'
```

Тести стріму (перший чанк приходить раніше, ніж upstream закінчив; обрив клієнта) запускають справжній uvicorn-сервер на вільному порту, бо транспорт у процесі буферизує тіло.

## Приклади

`/get` передає параметри запиту в upstream, повтори теж, і додає `"patched": true`:

```sh
curl -s "http://localhost:8000/get?foo=1&foo=2"
```

`/post` приймає будь-який валідний JSON, навіть з `curl -d`, який надсилає form Content-Type, і повертає його в полі `form` разом з `origin`:

```sh
curl -s -X POST http://localhost:8000/post -d '{"a": [1, {"b": 2}]}'
```

`/html` обгортає ціле слово «so» у `#`, зберігаючи регістр: `so` стає `#so#`, `So` стає `#So#`, а `also` і `soul` не змінюються:

```sh
curl -s http://localhost:8000/html
```

`/stream/{n}` стрімить n байтів без буферизації (n від 1 до 1048576); команда має вивести `1024`:

```sh
curl -N -s http://localhost:8000/stream/1024 | wc -c
```

Ідентифікатор запиту: шлюз повертає `X-Request-ID` клієнта (або генерує новий), передає його в upstream і пише в кожен запис логу:

```sh
curl -s -i -H "X-Request-ID: demo-123" http://localhost:8000/get
```

## Налаштування

Змінні оточення; без `.env` працюють значення за замовчуванням.

| Змінна | За замовчуванням | Що задає |
|---|---|---|
| `UPSTREAM_URL` | `http://httpbin:8080` | Адреса upstream |
| `CONNECT_TIMEOUT` | `2.0` | Секунди на підключення |
| `READ_TIMEOUT` | `5.0` | Секунди очікування між чанками відповіді |
| `WRITE_TIMEOUT` | `5.0` | Секунди на відправлення чанка |
| `POOL_TIMEOUT` | `2.0` | Секунди очікування вільного з'єднання в пулі |

## Помилки

| Ситуація | Відповідь |
|---|---|
| Таймаут upstream (будь-яка фаза) | 504 `{"detail": "upstream timeout"}` |
| Upstream недоступний | 502 `{"detail": "upstream unavailable"}` |
| Upstream відповів 4xx або 5xx | 502 `{"detail": "upstream error"}` |
| Невалідний JSON від upstream | 502 `{"detail": "upstream returned invalid JSON"}` |
| JSON від upstream неочікуваної форми | 502 `{"detail": "upstream returned unexpected JSON shape"}` |
| Невалідний вхід (тіло `/post`, `n` у `/stream`) | 422, тіло валідації FastAPI |
| Upstream зламався посеред стріму | З'єднання обривається: статус 200 уже надіслано, тож клієнт бачить обрив, а не обрізаний потік |

Збій підключення повторюється до двох разів; таймаути та 5xx не повторюються.

## Структура

```
app/
  main.py         create_app: спільний клієнт у lifespan, middleware, обробник помилок
  config.py       Settings зі змінних оточення
  upstream.py     спільний клієнт, відправлення в upstream, маппінг помилок
  routes.py       чотири ендпоінти та relay стріму
  models.py       моделі відповідей
  log.py          JSON-логи, request-id, middleware
tests/
  conftest.py     мок upstream, застосунок, живий сервер, збір логів
  test_api.py     ендпоінти, помилки, request-id
  test_stream.py  стрім, обрив клієнта, збій посеред стріму
```
