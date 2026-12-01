# OneC Agent

Мост между ИИ-агентом (DeepSeek Harness, Claude, Codex, Cursor и любым MCP-клиентом) и классическим
**Конфигуратором 1С:Предприятие**. Инструмент работает только через штатные механизмы платформы:
командную строку `1cv8 DESIGNER`, выгрузку/загрузку конфигурации в XML и `UpdateDBCfg`.
Никакой работы «как бот по экрану»: нет кликов, нет UI-автоматизации, нет скриншотов в рабочем цикле.

```
Агент  ──MCP/CLI──▶  onec-agent  ──1cv8 DESIGNER──▶  Конфигуратор (пакетный режим)
                         │                                  │
                         ├── workspace/ext/*.xml  ◀── DumpConfigToFiles
                         ├── metadata.jsonl      ◀── ConfigDumpInfo.xml
                         └── logs/*.out          ◀── /Out
```

## Как устроен репозиторий

- `onec_agent/` — универсальный коннектор к 1С (без задач, без доступов);
- `tasks/<задача>/` — локальная папка задачи (в Git не входит; правила — в `AGENTS.md`);
- `workspace/` — runtime: `base/`, `dumps/`, `logs/`, `state/`, `backups/` (в git не попадает);
- `docs/` — документация коннектора;
- [`AGENTS.md`](AGENTS.md) — регламент работы: как заводить новую задачу и не смешивать её с
  коннектором.

## Что уже проверено

Коннектор проверен на демонстрационной базе 1С:ERP 2.5.27 (платформа 8.5.1.1522, файловая ИБ):
создание расширения, создание справочника, загрузка/применение, `CheckConfig`, обратная выгрузка,
индексация метаданных и поиск. Тестовый полигон хранится локально в `tasks/agent-dsh-selftest/`; папка `tasks/` в `.gitignore`.

## Быстрый старт

Требования: Windows, Python 3.11+, установленная платформа 1С 8.3.10+ (проверено на 8.5.1),
файловая или клиент-серверная ИБ.

```powershell
cd C:\path\to\1c_dsh
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .

# автоопределение платформы и базы из %APPDATA%\1C\1CEStart\ibases.v8i
.\onec-agent.cmd init
.\onec-agent.cmd doctor
.\onec-agent.cmd status
```

`init` создаёт `1c-agent.toml` (он в `.gitignore`). Пример — [`1c-agent.example.toml`](1c-agent.example.toml):

```toml
[onec]
platform = "C:\\Program Files (x86)\\1cv8\\8.5.1.1522\\bin\\1cv8.exe"
connection = "File=\"C:\\Users\\user\\Documents\\1C\\DemoEnterprise20\";"
ib_name = "ERP Управление предприятием 2 (демо)"
user = ""
# пароль не хранится в файле; задайте ONEC_PASSWORD
workspace = "C:\\path\\to\\1c_dsh\\workspace"
```

Пароль не хранится в TOML: только `ONEC_PASSWORD`. Файл `1c-agent.toml` не коммитится.

## Основные команды

### Диагностика

```powershell
.\onec-agent.cmd status
.\onec-agent.cmd extensions
.\onec-agent.cmd backup
```

`status` показывает платформу, базу, workspace, признак блокировки Конфигуратором, список расширений,
наличие выгрузки и индекса метаданных, а также признак «основная конфигурация на поддержке».
Для ERP demo он равен `True` — это важно: основная конфигурация поддерживается поставщиком,
поэтому безопасный путь доработок — расширение.

### Выгрузка и поиск по метаданным

```powershell
# корень конфигурации + ConfigDumpInfo.xml (нужен для индекса)
.\onec-agent.cmd dump-root

# индекс всех имён метаданных (включая расширения)
.\onec-agent.cmd metadata-index

# поиск по полному имени
.\onec-agent.cmd metadata-search "Номенклатура" --limit 20

# частичная выгрузка конкретных объектов
.\onec-agent.cmd dump-objects --object Catalog.Валюты --object CommonModule.ОбщегоНазначения
```

Полная выгрузка ERP на x86-платформе — тяжёлая операция (несколько ГБ XML и высокий риск упереться
в 4 ГБ адресного пространства). Инструмент по умолчанию не делает полную выгрузку: используйте
`--object` / `--listFile`-подход и расширения.

### Новое расширение с объектом

```powershell
.\onec-agent.cmd new-extension MyExtension --synonym "Мое расширение" --catalog Товары
```

Команда:

1. закрывает Конфигуратор, если он открыт (файловая ИБ блокируется эксклюзивно);
2. делает выгрузку корня и языка базовой конфигурации, если их ещё нет в workspace;
3. генерирует `Configuration.xml`, `Languages/Русский.xml`, роль и XML справочника;
4. загружает расширение через `LoadConfigFromFiles -Extension`;
5. применяет через `UpdateDBCfg -Extension ... -Dynamic+`;
6. выгружает расширение обратно для проверки;
7. переоткрывает Конфигуратор, если он был открыт.

Флаг `--generate-only` создаёт только XML, без загрузки в ИБ.

### Изменение существующего расширения

```powershell
# выгрузить расширение в workspace/ext/<name>
.\onec-agent.cmd dump-extension MyExtension

# отредактировать XML/BSL (это делает агент)

# закрыть Конфигуратор, загрузить, обновить БД, проверить, вернуть Конфигуратор
.\onec-agent.cmd apply-extension MyExtension --dir .\workspace\ext\MyExtension

# синтаксический контроль
.\onec-agent.cmd check --extension MyExtension
```

### Основная конфигурация

Команды есть, но для ERP demo используйте их осторожно: конфигурация на поддержке.

```powershell
# частичная выгрузка
.\onec-agent.cmd dump-config --object Catalog.Валюты --dir .\workspace\dumps\main

# частичная загрузка: список файлов, а не объектов
.\onec-agent.cmd apply-config --dir .\workspace\dumps\main `
  --file Catalogs\Валюты.xml --file Configuration.xml

# полная загрузка (только для полного дампа!)
.\onec-agent.cmd apply-config --dir .\workspace\dumps\full --full
```

`apply-config` по умолчанию делает полную копию файловой ИБ в `workspace/backups` и переоткрывает
Конфигуратор. Для объектов поставщика платформа может потребовать снятия с поддержки — это
осознанное решение пользователя, инструмент не обходит ограничения поддержки.

## MCP-сервер

```powershell
.\onec-agent.cmd mcp
```

Сервер говорит по stdio (JSON-RPC 2.0, по одному JSON-объекту на строку). В нём 20 инструментов:
`onec_status`, `onec_list_extensions`, `onec_dump_root`, `onec_dump_objects`, `onec_dump_extension`,
`onec_load_extension`, `onec_update_db`, `onec_check`, `onec_create_extension`, `onec_create_catalog`,
`onec_apply_extension`, `onec_delete_extension`, `onec_backup`, `onec_close_designer`,
`onec_open_designer`, `onec_run_enterprise`, `onec_index_metadata`, `onec_search_metadata`,
`onec_read_text`, `onec_write_text`.

Пример конфигурации для любого MCP-клиента — [`examples/mcp.json`](examples/mcp.json).
Для DeepSeek Harness — [`examples/dsh-mcp.patch.yml`](examples/dsh-mcp.patch.yml): добавьте запись
в `~/.dsh/profiles/web/cordis.patch.yml` и перезапустите `dsh web`.

Важно: выгрузка/загрузка ERP и `UpdateDBCfg` могут занимать минуты. Поставьте большой таймаут
инструмента, например `toolCallTimeoutMs: 86400000` (24 часа). Сервер синхронный: каждый вызов
дожидается завершения команды 1С.

## Безопасность и ограничения

- **Эксклюзивная блокировка.** Файловая ИБ не может быть одновременно открыта Конфигуратором и
  обработана пакетным запуском. `apply-*`/`new-extension` закрывают Конфигуратор, а после —
  переоткрывают. Если в Конфигураторе есть несохранённые изменения, закройте его вручную.
- **Резервная копия.** `apply-config` и `backup` копируют каталог ИБ (включая `1Cv8.1CD`) в
  `workspace/backups` и сверяют размер. Для расширений копия опциональна (`--backup`).
- **Никаких скрытых изменений.** Пока агент не вызвал `apply-*`/`load-*`/`update-db`, база не
  меняется: все правки лежат в XML в workspace.
- **Поддержка.** Основная конфигурация ERP demo — на поддержке. Добавление новых объектов в
  расширение безопасно; изменение объектов поставщика в основной конфигурации может быть
  заблокировано платформой.
- **x86.** Установленная платформа 32-битная. Полная выгрузка ERP может не уложиться в память;
  используйте частичную выгрузку и расширения.
- **GUI-переоткрытие.** В сессии агента, запущенного в песочнице, `open-designer` может создать
  процесс без видимого окна. В обычном пользовательском терминале окно появляется. Если окно не
  появилось, откройте Конфигуратор вручную; база при этом уже разблокирована.
- **COM.** `V85.COMConnector` в этой установке зарегистрирован не полностью (`TYPE_E_LIBNOTREGISTERED`),
  поэтому автоматическая проверка через COM не используется. Проверка идёт через `CheckConfig`,
  обратную выгрузку и `DumpDBCfgList`.

## Что было найдено в интернете и что взято

- **Штатный режим агента Конфигуратора** (`/AgentMode`, SSH/SFTP) — официальный способ программной
  работы без экрана: connect/disconnect, dump/load, update-db. [1Ci KB](https://kb.1ci.com/1C_Enterprise_Platform/Functional_Highlights/Designer_agent_mode/?language=en)
  В этом инструменте используется пакетный режим `1cv8 DESIGNER`: он проще, не требует SSH-сервера и
  достаточен для цикла «выгрузил → отредактировал → загрузил → обновил БД». Agent mode можно добавить
  позже как ускоряющий транспорт.
- **1C: Platform Tools + MCP** — ближайший готовый полный цикл для VS Code/Cursor, но он завязан на
  VS Code, OneScript и vanessa-runner. [репозиторий](https://github.com/yellow-hammer/vscode-1c-platform-tools)
- **mcp-1c** (feenlace) — 19 инструментов чтения метаданных/данных через HTTP-сервис, без доработки
  конфигурации. [репозиторий](https://github.com/feenlace/mcp-1c)
- **MCP35** (Artuganov) — 51 инструмент для данных/CRUD в ERP, тоже не про XML-доработку. [репозиторий](https://github.com/Artuganov/MCP35)
- **cc-1c-skills / cfe-init** — генератор scaffold расширения; из него взята структура
  `Configuration.xml` расширения и приём с `ObjectBelonging=Adopted` для корня. [репозиторий](https://github.com/Nikolay-Shirokov/cc-1c-skills)

## Структура проекта

```
onec_agent/
  config.py       автоопределение платформы/ИБ, 1c-agent.toml
  platform.py     запуск 1cv8, процессы, dump/load/update/check, backup
  service.py      высокоуровневые сценарии (create/apply/status/index)
  xmlgen.py       генерация расширения и объектов, UTF-8 BOM + CRLF
  metadata.py     ConfigDumpInfo.xml -> JSONL-индекс и поиск
  cli.py          команды onec-agent
  mcp_server.py   stdio MCP (JSON-RPC 2.0)
tests/            unit-тесты генератора и индекса
examples/         примеры конфигурации MCP и TOML
tasks/            локальные задачи (gitignored, в репозиторий не входят)
workspace/        runtime: base/, ext/, dumps/, logs/, backups/, state/ (gitignored)
AGENTS.md         регламент работы с задачами
1c-agent.example.toml  пример конфигурации без доступов
```

## Лицензия и благодарности

Код инструмента — MIT. Идеи структуры расширения и шаблон `Configuration.xml` взяты из
MIT-проекта [cc-1c-skills](https://github.com/Nikolay-Shirokov/cc-1c-skills) (cfe-init).
1С:Предприятие — товарный знак фирмы «1С»; проект не аффилирован с «1С».
