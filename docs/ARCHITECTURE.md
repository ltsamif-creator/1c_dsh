# Архитектура OneC Agent

## 1. Принцип

Инструмент не управляет окнами Конфигуратора. Он вызывает `1cv8.exe` в пакетном режиме и обменивается
с ним файлами XML и командной строкой. Это штатный, документированный способ автоматизации
Конфигуратора; он не зависит от версии UI, разрешения экрана, шрифтов и локализации.

```
CLI / MCP tool
     │
     ▼
Service (service.py) ── сценарии: status, create_extension, apply_extension, apply_main_config
     │
     ├── OneC (platform.py) ── процессы, команды, backup, lock detection
     │        │
     │        └── 1cv8.exe DESIGNER ... /Out<log>
     │
     ├── XmlGen (xmlgen.py) ── Configuration.xml, Languages, Roles, Catalogs
     │
     └── Metadata (metadata.py) ── ConfigDumpInfo.xml → JSONL → поиск
```

## 2. Команды платформы

| Действие | Команда |
|---|---|
| Список расширений | `/DumpDBCfgList -AllExtensions` |
| Корень конфигурации | `/DumpConfigToFiles <dir> -listFile <list>` |
| Информация о версиях | `/DumpConfigToFiles <dir> -configDumpInfoOnly` |
| Частичная выгрузка объектов | `/DumpConfigToFiles <dir> -listFile <list>` |
| Выгрузка расширения | `/DumpConfigToFiles <dir> -Extension <name>` |
| Загрузка расширения | `/LoadConfigFromFiles <dir> -Extension <name>` |
| Частичная загрузка основной конфигурации | `/LoadConfigFromFiles <dir> -listFile <list> -Format Hierarchical -partial` |
| Применение к БД | `/UpdateDBCfg [-Extension <name>] [-Dynamic+]` |
| Проверка | `/CheckConfig -ThinClient -Server [-Extension <name>]` |
| Запуск 1С:Предприятия | `1cv8.exe ENTERPRISE /F"..."` |

Все команды выполняются с `/Out<log> /DisableStartupDialogs /DisableStartupMessages`.
Вывод 1С читается из файла в UTF-8 (BOM), а не из stdout: `1cv8.exe` — GUI-приложение.

## 3. Блокировка файловой ИБ

Файловая ИБ открывается Конфигуратором эксклюзивно. Поэтому:

1. `OneC.designer_processes()` находит `1cv8.exe` с `DESIGNER` и совпадением пути ИБ или имени ИБ.
2. Перед любой пакетной командой `assert_not_locked()` бросает `BaseLockedError`.
3. `close_designer()`:
   - сохраняет исходную командную строку в `workspace/state/designer.json`;
   - посылает `taskkill /PID` (WM_CLOSE);
   - ждёт до 30 с;
   - при необходимости делает `taskkill /F`.
4. `open_designer()` перезапускает сохранённую командную строку. Если в ней остались
   экранированные кавычки от неудачного запуска, командная строка собирается заново из
   `connection`/`ib_name`.

В песочнице агента GUI-процесс может стартовать без видимого окна. Это ограничение окружения,
а не логики: база при этом разблокирована, и Конфигуратор можно открыть вручную.

## 4. Генерация XML

### Корень расширения

`Configuration.xml` содержит:

- `ObjectBelonging=Adopted` — корень расширения «принят» к основной конфигурации;
- `ConfigurationExtensionPurpose` (`Patch`, `Customization`, `AddOn`);
- `NamePrefix`, `ConfigurationExtensionCompatibilityMode` из основной конфигурации;
- `DefaultLanguage` и `DefaultRoles`;
- `ChildObjects`: язык, роль, собственные объекты.

Формат XML берётся из `version` корня базовой конфигурации (в demo — `2.21`). Для формата 2.21
добавляются `xmlns:pal`, `<Caption/>`, `<ShortCaption/>`; для более старых — нет.

### Язык

Язык расширения — заимствованный: `ObjectBelonging=Adopted` и
`ExtendedConfigurationObject=<uuid языка базы>`. UUID берётся из выгрузки `Language.Русский`.
Если UUID нулевой, платформа может загрузить расширение, но не применить его из-за несовпадения
основного языка.

### Собственный справочник

Собственный объект расширения **не имеет** `ObjectBelonging` и `ExtendedConfigurationObject`.
В `InternalInfo` генерируются пять `GeneratedType` (`CatalogObject`, `CatalogRef`, `CatalogSelection`,
`CatalogList`, `CatalogManager`) со своими `TypeId`/`ValueId`. Минимальный набор свойств:

`Name`, `Synonym`, `Comment`, `Hierarchical`, `HierarchyType`, `LimitLevelCount`, `LevelCount`,
`FoldersOnTop`, `UseStandardCommands`, `Owners`, `SubordinationUse`, `CodeLength`, `DescriptionLength`,
`CodeType`, `CodeAllowedLength`, `CodeSeries`, `CheckUnique`, `Autonumbering`, `DefaultPresentation`.

Проверено: платформа принимает такой файл и достраивает стандартные реквизиты сама.

### Кодировка

Все XML пишутся в UTF-8 с BOM и CRLF — в каноне выгрузки Конфигуратора. Строки `ConfigDumpInfo.xml`
не обязательны для загрузки, но появляются после обратной выгрузки.

## 5. Метаданные

`ConfigDumpInfo.xml` — плоский список всех объектов и подобъектов с `id` и `configVersion`.
`metadata.py` читает его потоково (`iterparse`) и пишет JSONL:

```json
{"name":"Catalog.Товары","id":"...","config_version":"...","source":".../ConfigDumpInfo.xml"}
```

Индекс объединяет основную конфигурацию и все расширения из `workspace/base`, `workspace/ext`,
`workspace/dumps`; дубликаты по `(name,id)` отбрасываются. Поиск — подстрока по полному имени,
без загрузки всего индекса в память (потоковое чтение с лимитом).

## 6. MCP

`mcp_server.py` реализует JSON-RPC 2.0 поверх stdio: один JSON-объект на строку. Поддерживаются
`initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`, `resources/list`,
`prompts/list`. Инструменты вызывают те же функции `Service`, что и CLI, поэтому поведение
одинаково.

Каждый вызов синхронный. Для ERP выгрузка/загрузка/обновление могут занимать минуты; клиент
должен иметь достаточный `toolCallTimeoutMs`. Сервер пишет диагностику только в stderr, чтобы
не ломать JSON-RPC.

## 7. Инварианты безопасности

- Никаких изменений ИБ без явной команды `load-*`, `apply-*`, `update-db`, `delete-*`.
- `apply-*` сначала закрывает Конфигуратор, затем (для основной конфигурации) делает полную копию ИБ.
- `backup_ib` сверяет размер `1Cv8.1CD` источника и копии; при несовпадении — ошибка.
- Все пакетные команды проверяют код возврата; вывод сохраняется в `workspace/logs`.
- Частичная загрузка основной конфигурации требует явного списка файлов и `-partial`; полная —
  только с флагом `--full`, чтобы нельзя было случайно загрузить неполный каталог как полную конфигурацию.
- Основная конфигурация на поддержке не обходится: если платформа запрещает изменение объекта,
  команда завершится ошибкой, а не будет пытаться снять с поддержки.

## 8. Что можно добавить

- **AgentMode SSH** как транспорт для серии команд без перезапуска Конфигуратора.
- **BSL-парсер** и проверка синтаксиса модулей до загрузки.
- **Diff/rollback** на уровне XML-файлов и версий `ConfigDumpInfo.xml`.
- **Поддержка `.cf`/`.cfe`** через `/DumpCfg` и `/LoadCfg` для бинарных поставок.
- **Проверка прав/RLS** и поддержка ролей расширения (`Rights.xml`).
- **Автоматический git-репозиторий** для staging-каталога (сейчас git не установлен; можно
  использовать zip-снапшоты).
