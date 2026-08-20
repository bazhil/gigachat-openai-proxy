# gigachat-openai-proxy

OpenAI-совместимый HTTP-прокси для [GigaChat](https://developers.sber.ru/docs/ru/gigachat/api/overview). Нужен для [OpenCode](https://opencode.ai), Crush и любых клиентов, которые умеют ходить в `/v1/chat/completions`.

Прокси на Python 3.11+. Снаружи это обычный OpenAI API, внутри — OAuth GigaChat, сертификаты Минцифры и перевод agent-протокола (`tools` ↔ `functions`).

Ключ GigaChat, хост и порт задаются **переменными окружения**. Их можно один раз прописать в `.env`, Docker Compose или systemd — и больше не трогать.

## Один раз настроить и пользоваться

Нужны две вещи, они не смешиваются:

1. **Прокси** хранит настоящий ключ GigaChat и слушает порт.
2. **OpenCode** ходит в прокси как в OpenAI. В `opencode.json` ключ может быть любым (`local`) — прокси его не проверяет как ключ Сбера.

### 1. Окружение прокси

```bash
export GIGACHAT_CREDENTIALS='...авторизационные данные из кабинета GigaChat...'
export GIGACHAT_SCOPE=GIGACHAT_API_PERS
export GIGACHAT_PROXY_HOST=127.0.0.1
export GIGACHAT_PROXY_PORT=8080
```

То же самое в `.env` рядом с проектом, в `compose.yaml` или в `/etc/gigachat-openai-proxy.env`.

| Переменная | Назначение | По умолчанию |
| --- | --- | --- |
| `GIGACHAT_CREDENTIALS` или `GIGACHAT_API_KEY` | Base64(`client_id:client_secret`) | обязателен |
| `GIGACHAT_SCOPE` | `GIGACHAT_API_PERS` / `B2B` / `CORP` | `GIGACHAT_API_PERS` |
| `GIGACHAT_PROXY_HOST` | адрес прослушивания (`0.0.0.0` в Docker) | `127.0.0.1` |
| `GIGACHAT_PROXY_PORT` | порт | `8080` |

Старые имена тоже работают: `HOST`/`ADDR`, `PORT`.

### 2. Запуск (любой один способ)

Локальный процесс:

```bash
cd ~/gigachat-openai-proxy
cp .env.example .env   # впишите GIGACHAT_CREDENTIALS
./run.sh
```

Docker:

```bash
# .env в каталоге проекта: GIGACHAT_CREDENTIALS и при желании GIGACHAT_PROXY_PORT
docker compose up -d --build
```

systemd:

```bash
sudo cp examples/systemd/gigachat-openai-proxy.env.example /etc/gigachat-openai-proxy.env
sudo $EDITOR /etc/gigachat-openai-proxy.env
sudo cp examples/systemd/gigachat-openai-proxy.service /etc/systemd/system/
# поправьте User/WorkingDirectory/ExecStart под свой путь
sudo systemctl daemon-reload
sudo systemctl enable --now gigachat-openai-proxy
```

Проверка: `curl -s http://127.0.0.1:8080/health`

### 3. OpenCode — один глобальный конфиг

```bash
mkdir -p ~/.config/opencode
cp examples/opencode.json ~/.config/opencode/opencode.json
```

`baseURL` должен совпасть с хостом/портом прокси: по умолчанию `http://127.0.0.1:8080/v1`. Если сменили `GIGACHAT_PROXY_PORT=9090`, поменяйте и `baseURL`.

```bash
opencode auth login   # провайдер: gigachat, ключ любой, например local
```

Дальше OpenCode использует GigaChat, пока прокси запущен.

## Зачем отдельный прокси

У GigaChat chat completion похож на OpenAI, но coding-agent (OpenCode) ломается на деталях контракта:

| OpenAI / OpenCode | GigaChat v1 |
| --- | --- |
| `tools` / `tool_calls` / `tool_choice` | `functions` / `function_call` |
| `arguments` — JSON-строка | `arguments` — объект |
| несколько `system`/`developer` | одно `system` и строго первым |
| роль `tool`, поле `tool_call_id` | роль `function`, обязателен `name` |
| результат инструмента — любой текст | валидная JSON-строка |
| MCP-имена вроде `server/tool-name` | `^[a-zA-Z_][a-zA-Z0-9_]*$`, до 64 символов |
| `additionalProperties` / `$schema` / `nullable` | HTTP 400 |
| `content: null` при tool call | нельзя подменять на `""` (HTTP 422) |
| картинка в `content[]` | сначала `/files`, потом `attachments` |
| — | `functions_state_id` нельзя терять между шагами |

Слой совместимости собран по [Go-прокси](https://gitverse.ru/kmpavloff/openai-provider-gigachat) и [статье на Хабре](https://habr.com/ru/articles/1046321/).

## Конфигурация

Приоритет: переменные окружения → `.env` → `config.json` → значения по умолчанию.

| Параметр | Окружение | По умолчанию |
| --- | --- | --- |
| Ключ авторизации | `GIGACHAT_CREDENTIALS`, `GIGACHAT_API_KEY` | — |
| Scope | `GIGACHAT_SCOPE` | `GIGACHAT_API_PERS` |
| OAuth URL | `GIGACHAT_OAUTH_URL` | `https://ngw.devices.sberbank.ru:9443/api/v2/oauth` |
| API | `GIGACHAT_API_BASE` | `https://gigachat.devices.sberbank.ru/api/v1` |
| Хост прокси | `GIGACHAT_PROXY_HOST`, `HOST`, `ADDR` | `127.0.0.1` |
| Порт прокси | `GIGACHAT_PROXY_PORT`, `PORT` | `8080` |
| Логи | `LOG_LEVEL` | `INFO` |
| TLS | `GIGACHAT_VERIFY_SSL` | `true` |
| Доп. CA | `GIGACHAT_CA_CERT_DIR` | встроенные сертификаты Минцифры |

`config.json` в формате исходного Go-прокси по-прежнему принимается.

Ключ GigaChat: в [кабинете](https://developers.sber.ru/gigachat) скопируйте **Авторизационные данные** — Base64(`client_id:client_secret`).

## Что умеет прокси

- `GET /health`
- `GET /v1/models`
- `POST /v1/chat/completions` (обычный ответ и SSE)
- `POST /v1/embeddings`
- автоматический OAuth с кэшем токена и обновлением за 5 минут до истечения
- сертификаты Минцифры из пакета
- tool calling для OpenCode/MCP, включая `functions_state_id`
- загрузка base64-картинок в `/api/v2/files`

## Разработка

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Лицензия

MIT. Сертификаты Минцифры в `src/gigachat_openai_proxy/ca-cert/` публичны; исходники протокола — независимая Python-реализация, не форк Go-проекта.
