# gigachat-openai-proxy

OpenAI-compatible HTTP proxy for [GigaChat](https://developers.sber.ru/docs/ru/gigachat/api/overview). Use it with [OpenCode](https://opencode.ai), Crush, and any client that talks to `/v1/chat/completions`.

Python 3.11+. MIT license.

Идея: OpenAI-совместимый прокси к GigaChat из [kmpavloff/openai-provider-gigachat](https://gitverse.ru/kmpavloff/openai-provider-gigachat) и правила агентного протокола из [Overman775/opencode-gigachat-plugin](https://github.com/Overman775/opencode-gigachat-plugin) / [статьи на Хабре](https://habr.com/ru/articles/1046321/). Эти проекты не идентичны текущему: здесь отдельный HTTP-сервер на Python. Этот прокси я собрал с помощью Cursor под свою локальную машину (`.env`, Docker, systemd, OpenCode Desktop).

Снаружи — обычный OpenAI API. Внутри — OAuth GigaChat, сертификаты Минцифры и перевод agent-протокола (`tools` ↔ `functions`), без которого OpenCode на GigaChat получает 400/422.

---

## Содержание

- [Как это устроено](#как-это-устроено)
- [Требования](#требования)
- [Установка и запуск](#установка-и-запуск)
- [Переменные окружения](#переменные-окружения)
- [OpenCode](#opencode)
- [Crush](#crush)
- [HTTP API](#http-api)
- [Благодарности](#благодарности)
- [Зачем прокси, а не baseURL Сбера](#зачем-прокси-а-не-baseurl-сбера)
- [Разработка](#разработка)
- [Лицензия](#лицензия)

---

## Как это устроено

Два независимых слоя:

1. **Этот прокси** хранит настоящие авторизационные данные GigaChat, сам обновляет access token и слушает `http://127.0.0.1:8080/v1`.
2. **OpenCode** ходит в прокси как в OpenAI. В конфиге OpenCode ключ может быть любым (`local`). Это не ключ Сбера.

Пока прокси не запущен, OpenCode покажет `Cannot connect to API: connect ECONNREFUSED 127.0.0.1:8080`.

```
OpenCode / Crush  -->  http://127.0.0.1:8080/v1  -->  этот прокси  -->  GigaChat API
                         (фиктивный Bearer)           OAuth + TLS Минцифры
```

---

## Требования

- Python 3.11+
- Ключ из [кабинета GigaChat](https://developers.sber.ru/gigachat): поле **Авторизационные данные** — это Base64(`client_id:client_secret`)
- Для Docker: Docker Compose
- Для OpenCode: клиент CLI и/или Desktop; прокси должен работать параллельно

---

## Установка и запуск

```bash
git clone https://github.com/bazhil/gigachat-openai-proxy.git
cd gigachat-openai-proxy
cp .env.example .env
```

В `.env` укажите ключ:

```env
GIGACHAT_CREDENTIALS=...ваш_base64_ключ...
GIGACHAT_SCOPE=GIGACHAT_API_PERS
GIGACHAT_PROXY_HOST=127.0.0.1
GIGACHAT_PROXY_PORT=8080
```

Файл `.env` в git не коммитится.

### Локальный процесс

```bash
chmod +x run.sh
./run.sh
```

Эквивалент:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
gigachat-openai-proxy
```

Терминал не закрывайте, пока пользуетесь OpenCode.

Проверка:

```bash
curl -s http://127.0.0.1:8080/health
curl -s http://127.0.0.1:8080/v1/models -H "Authorization: Bearer local"
```

### Docker

```bash
docker compose up -d --build
```

Compose подставит `GIGACHAT_CREDENTIALS` из `.env` в каталоге проекта. Внутри контейнера прокси слушает `0.0.0.0`. С хоста OpenCode по-прежнему ходит на `http://127.0.0.1:8080/v1`.

### systemd

```bash
sudo cp examples/systemd/gigachat-openai-proxy.env.example /etc/gigachat-openai-proxy.env
sudo editor /etc/gigachat-openai-proxy.env
sudo cp examples/systemd/gigachat-openai-proxy.service /etc/systemd/system/
```

В unit-файле замените `YOUR_USER`, `WorkingDirectory` и `ExecStart` на свой путь (каталог клона и `.venv/bin/gigachat-openai-proxy`).

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now gigachat-openai-proxy
sudo systemctl status gigachat-openai-proxy
```

---

## Переменные окружения

Приоритет: **окружение процесса → `.env` → `config.json` → значения по умолчанию**.

| Переменная | Назначение | По умолчанию |
| --- | --- | --- |
| `GIGACHAT_CREDENTIALS` или `GIGACHAT_API_KEY` | Base64(`client_id:client_secret`) | обязателен |
| `GIGACHAT_SCOPE` | `GIGACHAT_API_PERS`, `GIGACHAT_API_B2B`, `GIGACHAT_API_CORP` | `GIGACHAT_API_PERS` |
| `GIGACHAT_PROXY_HOST` | адрес прослушивания (`0.0.0.0` в Docker) | `127.0.0.1` |
| `GIGACHAT_PROXY_PORT` | порт | `8080` |
| `GIGACHAT_OAUTH_URL` | OAuth | `https://ngw.devices.sberbank.ru:9443/api/v2/oauth` |
| `GIGACHAT_API_BASE` | Chat API | `https://gigachat.devices.sberbank.ru/api/v1` |
| `LOG_LEVEL` | `DEBUG` / `INFO` / `WARNING` / `ERROR` | `INFO` |
| `GIGACHAT_VERIFY_SSL` | проверка TLS | `true` |
| `GIGACHAT_CA_CERT_DIR` | дополнительные CA | встроенные сертификаты Минцифры |

Совместимы старые имена: `HOST` / `ADDR`, `PORT`, `GIGACHAT_AUTHORIZATION_KEY`. Можно использовать `config.json` в формате [Go-прокси](https://gitverse.ru/kmpavloff/openai-provider-gigachat).

---

## OpenCode

Подробный разбор CLI, Desktop, snap и типичных ошибок: **[docs/OPENCODE.md](docs/OPENCODE.md)**.

Кратко:

1. Запустите прокси (`./run.sh`).
2. Скопируйте `examples/opencode.json` в `~/.config/opencode/opencode.json`.
3. `baseURL` = `http://127.0.0.1:8080/v1`, `apiKey` = `local`.
4. Snap: `sudo snap install opencode --classic`.
5. Логин в терминале: `opencode auth login` → **Other** (GigaChat в списке нет) → id `gigachat` → ключ `local`. Не обязательно, если `apiKey` уже в JSON.
6. В Desktop **не ищите** «GigaChat» в каталоге моделей — его там нет. Очистите поиск и выберите модель из своего провайдера либо командой `/models`.
7. Пока открыт чат, прокси должен работать. Иначе `ECONNREFUSED 127.0.0.1:8080`.

---

## Crush

Пример: [`examples/crush.json`](examples/crush.json). `base_url` — тот же прокси, `api_key` — любой.

---

## HTTP API

| Метод | Путь |
| --- | --- |
| GET | `/health` |
| GET | `/v1/models` |
| POST | `/v1/chat/completions` (JSON и SSE) |
| POST | `/v1/embeddings` |

Заголовок `Authorization: Bearer ...` обязателен для `/v1/*` (совместимость с OpenAI-клиентами). Значение токена прокси не сверяет с кабинетом Сбера.

---

## Благодарности

Идею я взял из чужих репозиториев:

- [kmpavloff/openai-provider-gigachat](https://gitverse.ru/kmpavloff/openai-provider-gigachat) — OpenAI-совместимый HTTP-прокси к GigaChat (Go);
- [Overman775/opencode-gigachat-plugin](https://github.com/Overman775/opencode-gigachat-plugin) и [статья на Хабре](https://habr.com/ru/articles/1046321/) — как GigaChat встраивается в OpenCode (плагин, не прокси).

Они не совпадают с этим проектом один в один. Текущий Python-прокси я сделал с помощью Cursor, чтобы использовать GigaChat из OpenCode. Проекты, указанные выше не заработали из коробки, а мне было проще и интереснее завайбкодить аналог на python, нежели разбираться с продуктом, написанным на go или TypeScript.

---

## Зачем прокси, а не baseURL Сбера

Простой chat у GigaChat похож на OpenAI. У coding-agent сходство заканчивается:

| OpenAI / OpenCode | GigaChat v1 |
| --- | --- |
| `tools` / `tool_calls` / `tool_choice` | `functions` / `function_call` |
| `arguments` — JSON-строка | `arguments` — объект |
| несколько `system` / `developer` | одно `system`, строго первым |
| роль `tool`, поле `tool_call_id` | роль `function`, обязателен `name` |
| результат инструмента — любой текст | валидная JSON-строка |
| MCP-имена вроде `server/tool-name` | `^[a-zA-Z_][a-zA-Z0-9_]*$`, до 64 символов |
| `additionalProperties`, `$schema`, `nullable` | HTTP 400 |
| `content: null` при tool call | нельзя подменять на `""` (HTTP 422) |
| картинка в `content[]` | сначала `/files`, потом `attachments` |
| — | `functions_state_id` нельзя терять между шагами |

Идея оттуда же: [Go-прокси на GitVerse](https://gitverse.ru/kmpavloff/openai-provider-gigachat) и [плагин OpenCode](https://github.com/Overman775/opencode-gigachat-plugin). Этот репозиторий — отдельная реализация на Python, написанная с помощью Cursor.

---

## Разработка

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

---

## Лицензия

[MIT](LICENSE).

Сертификаты Минцифры в `src/gigachat_openai_proxy/ca-cert/` публичны. Не коммитьте `.env` и `config.json` с живым ключом.
