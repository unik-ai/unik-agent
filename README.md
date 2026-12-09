# unik-agent

Доступ ИИ-ассистентов к обработке файлов Unik: локальный MCP-сервер `unik-mcp`, скилл `unik-media` и плагин для Claude Code. Очистка метаданных фото и видео, профили устройств, уникальные копии видео (Уник), сравнение и проверка файлов — из Claude Code, Claude Desktop, claude.ai, Cursor, VS Code, Codex и OpenCode.

Ассистент работает от вашего имени по личному ключу: доступ и списания — те же, что в боте.

## Состав

| Часть | Что это |
|---|---|
| `unik_mcp` — пакет `unik-mcp` | Локальный MCP-сервер (stdio): десять инструментов, ходит в REST API `/v1`. |
| `skills/unik-media` | Скилл для агентов: когда применять, порядок работы, ошибки и скрипт загрузки для удалённого сервера. |
| `plugins/unik` | Плагин Claude Code (`unik`) и портативный плагин формата Agent Plugins. |
| `.claude-plugin/marketplace.json` | Маркетплейс `unik-agent`. |

## Источник истины — шлюз

Какие есть функции, опции, пресеты и лимиты, знает только шлюз: ассистент берёт их из ответов `list_features`, `list_unik_presets` и `account`, а не из плагина. В плагине нет таблиц и цифр, которые могут устареть: остаются манифест, тонкий скилл (когда применять, порядок работы, загрузка файла) и локальный сервер `unik-mcp`.

Если локальный сервер старее версии, которую ждёт шлюз, `account` и `list_features` возвращают поле `plugin_update` с подсказкой, и ассистент показывает её вам.

## Ключ

Ключ выдаёт бот: меню → **«Подключить к ИИ»** → получить ключ. Ключ показывается один раз; при перевыпуске прежний сразу перестаёт работать.

Два способа подключения:

- **Локальный сервер** (этот репозиторий): ассистент передаёт путь к файлу, сервер сам заливает файл и сохраняет результат на диск.
- **Удалённый сервер** `<адрес API>/mcp`: файл заливает агент по одноразовой ссылке (`create_upload_url`), результат приходит ссылкой на 30 минут.

Инструменты у обоих одинаковые: `account`, `list_features`, `list_unik_presets` (пресеты копий и схема своих настроек), `list_profiles`, `set_active_profile`, `search_city`, `get_settings`, `update_settings`, `start_job`, `job_status`, `cancel_job`. Инструменты отвечают сразу; статус задания ассистент опрашивает через `job_status` раз в 5–10 секунд.

## Лимиты

- Размер файла: видео до 100 МБ, фото до 60 МБ по умолчанию. Точные значения — `account` → `limits` (`max_video_mb`, `max_file_mb`).
- Длина видео — `limits.video_max_seconds`, для копий Уника — `limits.unik_max_seconds`.
- Одно задание на аккаунт одновременно, 30 загрузок в час, 120 запросов в минуту.
- Загрузка живёт 1 час, ссылка на результат — 30 минут.

Локальный `start_job` сверяет размер с лимитами до загрузки и сразу возвращает понятную ошибку. Загрузка видео может занять больше 60 секунд — столько длится таймаут вызова инструмента у некоторых клиентов.

## Адрес API

`https://app.api-unik.ru` — без завершающего слэша; удалённый MCP доступен по `https://app.api-unik.ru/mcp`.

## Claude Code

Плагин (спросит ключ и адрес API при включении):

```
/plugin marketplace add unik-ai/unik-agent
/plugin install unik@unik-agent
```

Тот же сервер вручную:

```bash
claude mcp add --transport stdio unik \
  --env UNIK_API_KEY=uk_… --env UNIK_API_URL=https://app.api-unik.ru \
  -- uvx --from git+https://github.com/unik-ai/unik-agent unik-mcp
```

Нужен [uv](https://docs.astral.sh/uv/): команда `uvx` ставит пакет во временное окружение. Удалённый сервер:

```bash
claude mcp add --transport http unik https://app.api-unik.ru/mcp --header "Authorization: Bearer uk_…"
```

### Обновление плагина

Плагин Claude Code обновляется командой: автообновление для сторонних маркетплейсов выключено.

```
claude plugin update unik@unik-agent
```

Новая версия загружается в следующей сессии или после `/reload-plugins`; внутри сессии — `/plugin` → **Installed** → `unik` → **Update now**.

Сервер, подключённый вручную через `uvx` (Claude Desktop, Cursor, VS Code, Codex, OpenCode), обновлять командой не нужно: при каждом запуске `uvx` сверяется с веткой `main` репозитория и ставит свежий коммит. Перезапустите ассистента.

## Claude Desktop

В файл `claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\Claude\`, Linux: `~/.config/Claude/`) добавить:

```json
{
  "mcpServers": {
    "unik": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/unik-ai/unik-agent", "unik-mcp"],
      "env": { "UNIK_API_KEY": "uk_…", "UNIK_API_URL": "https://app.api-unik.ru" }
    }
  }
}
```

Если сервер не запускается — укажите в `command` полный путь к `uvx` (`which uvx`).

## claude.ai

Settings → Connectors → добавить свой коннектор: адрес `https://app.api-unik.ru/mcp`, способ входа «API key», отправка «Authorization: Bearer».

Скилл: Settings → Capabilities → Skills → загрузить архив папки `skills/unik-media` (`SKILL.md` в корне архива).

## Cursor

Файл `~/.cursor/mcp.json` (или `.cursor/mcp.json` в проекте):

```json
{
  "mcpServers": {
    "unik": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/unik-ai/unik-agent", "unik-mcp"],
      "env": { "UNIK_API_KEY": "uk_…", "UNIK_API_URL": "https://app.api-unik.ru" }
    }
  }
}
```

## VS Code

Файл `~/.copilot/mcp-config.json` (для всех проектов) или `.mcp.json` в корне проекта — собственный формат Copilot по [документации VS Code](https://code.visualstudio.com/docs/agents/reference/mcp-configuration):

```json
{
  "mcpServers": {
    "unik": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/unik-ai/unik-agent", "unik-mcp"],
      "env": { "UNIK_API_KEY": "${UNIK_API_KEY}", "UNIK_API_URL": "${UNIK_API_URL}" }
    }
  }
}
```

Значения `${…}` берутся из окружения компьютера, где работает сервер. Удалённый сервер:

```json
{
  "mcpServers": {
    "unik": {
      "type": "http",
      "url": "https://app.api-unik.ru/mcp",
      "headers": { "Authorization": "Bearer ${UNIK_API_KEY}" }
    }
  }
}
```

Формат `.vscode/mcp.json` с ключом `servers` и переменными `${input:…}` / `${env:…}` документация называет устаревшим (Local harness); для новых настроек — файлы выше.

## Codex

Файл `~/.codex/config.toml`, локальный сервер:

```toml
[mcp_servers.unik]
command = "uvx"
args = ["--from", "git+https://github.com/unik-ai/unik-agent", "unik-mcp"]
env = { "UNIK_API_KEY" = "uk_…", "UNIK_API_URL" = "https://app.api-unik.ru" }
```

Удалённый сервер (ключ — в переменной окружения `UNIK_API_KEY`):

```toml
[mcp_servers.unik]
url = "https://app.api-unik.ru/mcp"
bearer_token_env_var = "UNIK_API_KEY"
```

Плагин из маркетплейса репозитория — `codex plugin marketplace add unik-ai/unik-agent` — приносит скилл; MCP-сервер подключается одной из записей `config.toml` выше.

## OpenCode

Ключ — в переменной окружения, не в файле; `{env:UNIK_API_KEY}` подставляет её значение:

```bash
export UNIK_API_KEY=uk_…
```

Файл `opencode.json`, локальный сервер:

```json
{
  "mcp": {
    "servers": {
      "unik": {
        "type": "local",
        "command": ["uvx", "--from", "git+https://github.com/unik-ai/unik-agent", "unik-mcp"],
        "environment": { "UNIK_API_KEY": "{env:UNIK_API_KEY}", "UNIK_API_URL": "https://app.api-unik.ru" }
      }
    }
  }
}
```

Удалённый сервер:

```json
{
  "mcp": {
    "servers": {
      "unik": {
        "type": "remote",
        "url": "https://app.api-unik.ru/mcp",
        "oauth": false,
        "headers": { "Authorization": "Bearer {env:UNIK_API_KEY}" }
      }
    }
  }
}
```

## Скилл без плагина

```bash
npx skills add unik-ai/unik-agent
```

Или скопировать папку `skills/unik-media` в папку скиллов агента (`.claude/skills/`, `.agents/skills/`).

## Безопасность ключа

- Ключ живёт только в настройках MCP-сервера или в переменной окружения; плагин Claude Code держит его в защищённом хранилище.
- Не вставляйте ключ в чат, файлы проекта и коммиты. Ассистенту он не нужен: вызовы идут через сервер.
- Ссылки на результат работают без ключа и живут 30 минут.
- Потеряли ключ — перевыпустите его в боте: прежний перестанет работать сразу.

## Разработка

```bash
uv sync --extra dev
uv run pytest -q
```

Серверу нужны `UNIK_API_KEY` и `UNIK_API_URL`; без них он пишет, чего не хватает, и завершается.

Лицензия: MIT.

Обновлено: 2026-12-09
