# Архитектура проекта, расход токенов и UML-диаграммы

Документ описывает техническое устройство **Dota 2 Meta & Team Tracker** (`E:\stratz`), бюджет запросов к STRATZ GraphQL API и визуальную модель системы (UML).

---

## 1. Расход токенов / квот STRATZ API

В STRATZ API нет оплаты за LLM-токены — используется **rate-limit квота по количеству GraphQL-запросов** на ваш API Token (JWT).

### Лимиты бесплатного Default Token (STRATZ)
| Окно | Лимит запросов (по заголовкам API) | Требование STRATZ |
| :--- | :---: | :--- |
| В секунду | **8** | Заголовок `User-Agent: STRATZ_API` |
| В минуту | **150** | Заголовок `Authorization: Bearer <token>` |
| В час | **1 500** | Указание атрибуции (ссылки на STRATZ.com) |
| В сутки | **15 000** | Бесплатно (остаток читается из `X-RateLimit-Remaining-*`) |

### Сколько запросов тратит наше приложение?
Архитектура построена так, чтобы расход был **минимальным**:

| Действие | Провайдер | Запросов STRATZ | Как оптимизировано |
| :--- | :--- | :---: | :--- |
| Список героев, предметов, новых героев и патчей | Valve Datafeed | **0** | Идет в бесплатный `dota2.com/datafeed` |
| Иконки героев, предметов и Steam-аватарки | Valve Fastly / Steam CDN | **0** | Скачиваются один раз локально в `images/` |
| Обновление меты (1 режим + ранг + роль) | STRATZ GraphQL | **1** | Один запрос `heroStats.winDay(take: 14)` сразу отдает все 127 героев и данные для расчета 3-дневного тренда WR |
| Сборка предметов героя (Early / Core / Late) | STRATZ GraphQL | **1** | `heroStats.itemFullPurchase` подгружается по клику и кэшируется в SQLite (`meta_hero_items`) |
| Обновление всей команды (5 игроков + аватарки) | STRATZ GraphQL | **1** | **Batch-запрос** `players(steamAccountIds: [...])` забирает профили, аватарки, ранги и пул героев всех игроков за 1 вызов |
| Переключение вкладок / поиск / сортировка / смена режима (если уже в БД) | Локальная SQLite | **0** | Интерфейс всегда читает данные из `data/dota_meta.db` |
| Автосинхронизация при запуске | STRATZ GraphQL | **0–2** | Срабатывает только если кэш старше `CACHE_TTL_MINUTES` (по умолчанию 60 минут) |

### Итоговый прогноз расхода
* **1 полное нажатие «Обновить данные»** = **2 запроса STRATZ** (или **1**, если список команды еще пуст).
* **Активный день использования** (запуск + 15 ручных обновлений разных режимов/фильтров) ≈ **20–30 запросов/день** — это **0.3%** от бесплатного дневного лимита (10 000/день).
* Даже если в будущем вы добавите сбор детальных сборок предметов для топ-20 героев (+20 запросов за цикл), вы всё равно останетесь в пределах **< 5%** квоты.
* Все вызовы автоматически записываются в таблицу `api_usage_log` и выводятся на вкладке **«Основная информация»**.

---

## 2. Компонентная диаграмма архитектуры (Component Diagram)

```mermaid
flowchart LR
    subgraph Desktop["Desktop App (PySide6)"]
        MW["MainWindow\n(GameMode Switcher + Nav)"]
        P1["OverviewPage\n(Patch, New Heroes, Quota, Token)"]
        P2["MetaPage\n(Meta Table + Filters)"]
        P3["TeamPage\n(Team Roster + Hero Pool)"]
        WK["SyncWorker (QThread)"]
        MW --> P1
        MW --> P2
        MW --> P3
        MW --> WK
    end

    subgraph Core["Application Layer"]
        SS["SyncService\n(Meta Delta + Orchestration)"]
        DB["DatabaseManager\n(SQLite WAL)"]
        CFG["Config & .env"]
    end

    subgraph External["External APIs"]
        STRATZ["STRATZ GraphQL API\napi.stratz.com/graphql"]
        VALVE["Valve Datafeed\ndota2.com/datafeed"]
    end

    P1 -. reads .-> DB
    P2 -. reads .-> DB
    P3 -. reads .-> DB
    WK --> SS
    SS --> DB
    SS --> STRATZ
    SS --> VALVE
    SS --> CFG
```

---

## 3. UML-диаграмма классов (Class Diagram)

```mermaid
classDiagram
    class MainWindow {
        -DatabaseManager db
        -SyncService sync_service
        -SyncWorker _worker
        +current_game_mode() str
        +trigger_full_sync()
        +trigger_meta_sync(bracket_id, position_id)
        +trigger_team_sync()
        -_refresh_all_views()
        -_on_sync_finished(report)
    }

    class OverviewPage {
        -DatabaseManager db
        +Signal token_saved
        +refresh_from_db(game_mode)
    }

    class MetaPage {
        -DatabaseManager db
        +Signal request_sync_meta
        +current_bracket() str
        +current_position() str
        +refresh_from_db(game_mode)
    }

    class TeamPage {
        -DatabaseManager db
        +Signal request_sync_team
        +Signal team_changed
        +refresh_from_db(game_mode)
        -_add_member()
        -_remove_selected_member()
    }

    class SyncWorker {
        -SyncService sync_service
        +Signal finished_report
        +run()
    }

    class SyncService {
        -DatabaseManager db
        -ValveDatafeedClient valve
        +is_cache_stale(game_mode, bracket, pos) bool
        +sync_constants() tuple
        +sync_meta(game_mode, bracket, pos) SyncReport
        +sync_team(game_mode) SyncReport
        +sync_all(...) SyncReport
    }

    class StratzClient {
        -str token
        +execute_query(query, variables) StratzCallResult
        +fetch_meta_win_day(game_mode, bracket, pos, take_days) StratzCallResult
        +fetch_team_players(steam_ids, game_mode) StratzCallResult
        +fetch_constants() StratzCallResult
    }

    class ValveDatafeedClient {
        +fetch_heroes(language) tuple
        +fetch_patches(language) tuple
    }

    class DatabaseManager {
        -Path db_path
        +upsert_heroes(heroes) int
        +upsert_patches(patches) int
        +replace_meta_stats(mode, bracket, pos, rows) int
        +get_meta_stats(mode, bracket, pos, search) list
        +add_or_update_team_member(sid, name, role)
        +save_player_stats(...)
        +get_team_summaries(mode) list
        +get_player_hero_stats(sid, mode) list
        +log_api_call(...)
        +get_api_usage_summary() ApiUsageSummary
    }

    MainWindow *-- OverviewPage
    MainWindow *-- MetaPage
    MainWindow *-- TeamPage
    MainWindow --> SyncWorker : launches
    SyncWorker --> SyncService : runs in QThread
    SyncService --> DatabaseManager : reads/writes
    SyncService --> StratzClient : queries meta & team
    SyncService --> ValveDatafeedClient : queries heroes & patches
    OverviewPage --> DatabaseManager
    MetaPage --> DatabaseManager
    TeamPage --> DatabaseManager
```

---

## 4. UML-диаграмма последовательности (Sequence Diagram)

Показывает реактивный поток обновления при запуске приложения или нажатии **«Обновить данные»**:

```mermaid
sequenceDiagram
    actor User as Пользователь
    participant UI as MainWindow (UI Thread)
    participant Worker as SyncWorker (QThread)
    participant Sync as SyncService
    participant Valve as Valve Datafeed
    participant Stratz as STRATZ GraphQL
    participant DB as SQLite (dota_meta.db)

    User->>UI: Запуск приложения / Нажатие «Обновить» (F5)
    UI->>DB: Мгновенное чтение кэша (если есть)
    DB-->>UI: Сохраненные данные -> рендер таблиц
    UI->>Worker: start(game_mode, bracket, position)
    Worker->>Sync: sync_all(...)

    Sync->>Valve: GET /datafeed/herolist & /patchnoteslist
    Valve-->>Sync: Герои (+ [NEW]) и патчи (0 квот STRATZ)
    Sync->>DB: upsert_heroes(), upsert_patches(), log_api_call("VALVE")

    Sync->>Stratz: POST /graphql heroStats.winDay (1 запрос)
    Stratz-->>Sync: Дневная статистика (14 дней)
    Sync->>Sync: Расчет WR%, PR%, Delta WR (3д)
    Sync->>DB: replace_meta_stats(), log_api_call("STRATZ")

    alt В команде есть игроки
        Sync->>Stratz: POST /graphql players(steamAccountIds: [...]) (1 batch-запрос)
        Stratz-->>Sync: Ранги + heroesPerformance в выбранном режиме
        Sync->>DB: save_player_stats(), log_api_call("STRATZ")
    end

    Sync-->>Worker: SyncReport(ok, stats, api_calls_made)
    Worker-->>UI: Signal finished_report(report)
    UI->>DB: _refresh_all_views(game_mode)
    DB-->>UI: Актуальные витрины
    UI-->>User: Обновленные таблицы + статус внизу окна
```

---

## 5. ER-диаграмма базы данных SQLite (`data/dota_meta.db`)

```mermaid
erDiagram
    HEROES {
        int hero_id PK
        text name
        text display_name
        text ru_name
        text primary_attr
        int is_new
        text updated_at
    }

    PATCHES {
        text version PK
        int release_timestamp
        int is_latest
    }

    META_HERO_STATS {
        int hero_id PK, FK
        text game_mode PK
        text bracket_id PK
        text position_id PK
        int match_count
        int win_count
        real win_rate
        real pick_rate
        real win_rate_delta
        text updated_at
    }

    TEAM_MEMBERS {
        int steam_account_id PK
        text custom_name
        text role_note
        text created_at
    }

    PLAYER_MODE_STATS {
        int steam_account_id PK, FK
        text game_mode PK
        text persona_name
        int season_rank
        int match_count
        int win_count
        real win_rate
        text updated_at
    }

    PLAYER_HERO_STATS {
        int steam_account_id PK, FK
        text game_mode PK
        int hero_id PK, FK
        int match_count
        int win_count
        real win_rate
        real imp
        text updated_at
    }

    API_USAGE_LOG {
        int id PK
        text provider
        text operation
        int status_code
        int cost_units
        int duration_ms
        text error_message
        text created_at
    }

    APP_METADATA {
        text key PK
        text value
    }

    HEROES ||--o{ META_HERO_STATS : "has meta rows"
    HEROES ||--o{ PLAYER_HERO_STATS : "played by players"
    TEAM_MEMBERS ||--o{ PLAYER_MODE_STATS : "has mode summary"
    TEAM_MEMBERS ||--o{ PLAYER_HERO_STATS : "has hero pool"
```

---

## 6. Как развивать проект дальше (Roadmap)

Текущая модульная структура (`api` -> `services` -> `database` -> `ui`) позволяет легко наращивать функционал без переписывания ядра:

1. **Совместные матчи команды (Stack Synergy):** добавить GraphQL-запрос `matches(request: { withFriendSteamAccountIds: [...] })` — считать общий винрейт именно когда вы играете пати вместе, и лучшие связки героев вашей команды.
2. **Карточка героя и билды:** по двойному клику на героя в таблице `MetaPage` открывать диалог с лучшими аспектами (facets), предметами по таймингам и контрпиками (`heroStats.itemFullPurchase`, `heroStats.matchUp`).
3. **Иконки и графики:** подключить локальный кэш иконок с CDN Valve и графики динамики винрейта (на `matplotlib` или `pyqtgraph`) поверх уже существующей истории в БД.
4. **История снапшотов по патчам:** добавить таблицу `meta_history` для сравнения винрейта героев между патчами (например, `7.38` vs `7.39`).
