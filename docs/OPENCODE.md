# OpenCode + GigaChat

Пошаговая инструкция. Прокси должен быть запущен **до** того, как вы пишете в чат OpenCode.

Ключ Сбера живёт только в `.env` прокси. OpenCode его не знает.

## 0. Прокси

```bash
cd /path/to/gigachat-openai-proxy
cp .env.example .env          # впишите GIGACHAT_CREDENTIALS
./run.sh
```

Окно не закрывайте. Проверка:

```bash
curl -s http://127.0.0.1:8080/health
# {"status":"ok","version":"0.1.0"}
```

Если `curl: Failed to connect ... 8080` — OpenCode тоже получит `ECONNREFUSED`. Сначала поднимите прокси.

## 1. Конфиг OpenCode

Скопируйте пример в глобальный конфиг (действует во всех проектах):

```bash
mkdir -p ~/.config/opencode
cp examples/opencode.json ~/.config/opencode/opencode.json
cp examples/opencode.json ~/.config/opencode/opencode.jsonc
```

Либо положите `opencode.json` в корень конкретного репозитория.

Обязательные поля:

| Поле | Значение |
| --- | --- |
| id провайдера | `gigachat` |
| `npm` | `@ai-sdk/openai-compatible` |
| `options.baseURL` | `http://127.0.0.1:8080/v1` (не URL Сбера) |
| `options.apiKey` | любое слово, например `local` |
| `models` | id моделей GigaChat, как в API |

Если сменили `GIGACHAT_PROXY_PORT`, поменяйте и `baseURL`.

Готовый файл: [`examples/opencode.json`](../examples/opencode.json). Для OpenCode v2 — [`examples/opencode.v2.jsonc`](../examples/opencode.v2.jsonc).

## 2. Два приложения OpenCode

На Linux часто стоят сразу два клиента, и они не одно и то же:

| Клиент | Как запускается | Логин |
| --- | --- | --- |
| CLI / TUI | `opencode` (в т.ч. snap) | `opencode auth login` |
| Desktop | меню приложений, `/opt/OpenCode/...` | `/connect` в поле чата |

Конфиг `~/.config/opencode/` общий. Учётные данные CLI пишутся в `~/.local/share/opencode/auth.json`.

### Snap

Пакет классический:

```bash
sudo snap install opencode --classic
```

Без `--classic` snap откажется ставиться.

### Терминал: `opencode auth login`

1. Запустите `opencode auth login`.
2. В списке **нет** пункта GigaChat. Стрелками вниз до **Other** (или начните печатать `other`).
3. Provider id: `gigachat`.
4. API key: `local` (не ключ из кабинета Сбера).
5. Появится предупреждение, что нужен ещё `opencode.json` — модели задаются только там.

Если в JSON уже есть `"apiKey": "local"`, этот шаг можно пропустить.

### Desktop: выбор модели

Поиск в окне «Выбрать модель» смотрит **публичный каталог** (OpenAI, Kimi, Zen…). Строки `GigaChat` там нет — будет «Модели не найдены». Это не ошибка прокси.

Кнопка «+ Подключить провайдера» тоже про каталог, не про локальный прокси.

Как выбрать GigaChat в GUI:

1. Полностью закройте Desktop и откройте снова (чтобы перечитал JSON).
2. Откройте список моделей и **сотрите поиск**.
3. Пролистайте своих провайдеров: **GigaChat 2 Max / Pro / 2**.
4. Либо в поле чата команда `/models`.

Эквивалент логина в GUI: в поле ввода `/connect` → Other → `gigachat` → `local`.

## 3. Проверка

В чате: «Привет». Должен ответить GigaChat.

Пока открыт OpenCode, процесс `./run.sh` должен работать.

## Частые ошибки

| Симптом | Причина | Что делать |
| --- | --- | --- |
| `ECONNREFUSED 127.0.0.1:8080` | прокси не запущен | `./run.sh`, затем `curl` на `/health` |
| «Модели не найдены» при поиске GigaChat | поиск по каталогу, не по JSON | очистить поиск, перезапустить Desktop |
| connection refused после логина | логин ≠ запуск прокси | поднять прокси отдельно |
| 401 | нет `apiKey` / Bearer | `local` в JSON или `/connect` |
| 400/422 на tools | запрос ушёл в Сбер напрямую | `baseURL` должен быть прокси, не `ngw.devices.sberbank.ru` |
| snap без `--classic` | режим изоляции | `sudo snap install opencode --classic` |
