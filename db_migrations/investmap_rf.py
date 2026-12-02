# -*- coding: utf-8 -*-
"""Инвесткарта РФ: снимки, реестр мониторинга, назначения менеджеров.

Вынесено из migrations.py без изменения кода; все функции принимают conn.
"""


def _migrate_investmap_rf_snapshot_tables(conn):
    """Создаёт read-only хранилище API-снимков Инвестиционной карты РФ."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS investmap_rf_card_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            global_id INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            fetched_at_utc TEXT NOT NULL,
            filling_level INTEGER,
            region_code INTEGER,
            UNIQUE(global_id, payload_sha256)
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_snapshots_card_fetched
            ON investmap_rf_card_snapshots(global_id, fetched_at_utc);

        CREATE TABLE IF NOT EXISTS investmap_rf_card_changes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            global_id INTEGER NOT NULL,
            previous_snapshot_id INTEGER NOT NULL,
            current_snapshot_id INTEGER NOT NULL,
            field_path TEXT NOT NULL,
            old_value_json TEXT,
            new_value_json TEXT,
            detected_at_utc TEXT NOT NULL,
            FOREIGN KEY (previous_snapshot_id)
                REFERENCES investmap_rf_card_snapshots(id),
            FOREIGN KEY (current_snapshot_id)
                REFERENCES investmap_rf_card_snapshots(id)
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_changes_card_detected
            ON investmap_rf_card_changes(global_id, detected_at_utc);
        """
    )


def _migrate_investmap_rf_monitor_registry_tables(conn):
    """Создаёт реестр отслеживаемых площадок и журнал событий импорта."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS investmap_rf_monitored_cards (
            global_id INTEGER PRIMARY KEY,
            is_active INTEGER NOT NULL DEFAULT 1,
            source_filename TEXT NOT NULL,
            imported_at_utc TEXT NOT NULL,
            last_seen_import_at_utc TEXT NOT NULL,
            last_source_status TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_monitored_cards_active
            ON investmap_rf_monitored_cards(is_active, global_id);

        CREATE TABLE IF NOT EXISTS investmap_rf_monitor_registry_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            global_id INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            previous_status TEXT,
            current_status TEXT NOT NULL,
            source_filename TEXT NOT NULL,
            occurred_at_utc TEXT NOT NULL,
            reason TEXT,
            changed_by_user_id INTEGER
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_registry_events_card
            ON investmap_rf_monitor_registry_events(global_id, id DESC);
        """
    )
    event_columns = {
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(investmap_rf_monitor_registry_events)"
        ).fetchall()
    }

    if "reason" not in event_columns:
        conn.execute(
            """
            ALTER TABLE investmap_rf_monitor_registry_events
            ADD COLUMN reason TEXT
            """
        )

    if "changed_by_user_id" not in event_columns:
        conn.execute(
            """
            ALTER TABLE investmap_rf_monitor_registry_events
            ADD COLUMN changed_by_user_id INTEGER
            """
        )
    card_columns = {
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(investmap_rf_monitored_cards)"
        ).fetchall()
    }

    card_columns_to_add = (
        ("last_api_check_at_utc", "TEXT"),
        ("last_api_check_status", "TEXT"),
        ("last_api_check_error", "TEXT"),
        (
            "api_not_found_pending_decision",
            "INTEGER NOT NULL DEFAULT 0",
        ),
        ("api_not_found_detected_at_utc", "TEXT"),
        ("object_created_at", "TEXT"),
    )

    for column_name, column_type in card_columns_to_add:
        if column_name not in card_columns:
            conn.execute(
                "ALTER TABLE investmap_rf_monitored_cards "
                f"ADD COLUMN {column_name} {column_type}"
            )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS
            idx_investmap_rf_monitored_cards_pending_decision
        ON investmap_rf_monitored_cards(
            api_not_found_pending_decision,
            is_active,
            global_id
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS
            idx_investmap_rf_monitored_cards_object_created_at
        ON investmap_rf_monitored_cards(
            object_created_at,
            global_id
        )
        """
    )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS
            idx_investmap_rf_registry_events_period_type
        ON investmap_rf_monitor_registry_events(
            occurred_at_utc,
            event_type,
            global_id
        )
        """
    )


_INVESTMAP_RF_MUNICIPALITY_MANAGER_RULES = [
    ("Балахнинской муниципальный округ", "Балахн", "Гусев Олег Викторович"),
    ("м.о.г.Чкаловск", "Чкалов", "Гусев Олег Викторович"),
    ("Городецкий муниципальный округ", "Городец", "Гусев Олег Викторович"),
    ("м.о.Сокольский", "Сокольск", "Гусев Олег Викторович"),
    ("Городской округ город Бор", "Бор", "Гусев Олег Викторович"),
    ("Ковернинский муниципальный округ", "Ковернин", "Гусев Олег Викторович"),
    ("м.о.г.м.о.Семеновский", "Семенов", "Гусев Олег Викторович"),
    ("Воскресенский муниципальный округ", "Воскресенск", "Зайцева Галина Павловна"),
    ("Краснобаковский муниципальный округ", "Краснобак", "Зайцева Галина Павловна"),
    ("Варнавинский муниципальный округ", "Варнав", "Зайцева Галина Павловна"),
    ("Ветлужский муниципальный округ", "Ветлуж", "Зайцева Галина Павловна"),
    ("Уренский муниципальный округ", "Урен", "Зайцева Галина Павловна"),
    ("Тонкинский муниципальный округ", "Тонкин", "Зайцева Галина Павловна"),
    ("Шарангский муниципальный округ", "Шаранг", "Зайцева Галина Павловна"),
    ("м.о.г.Шахунья", "Шахун", "Зайцева Галина Павловна"),
    ("Тоншаевский муниципальный округ", "Тоншаев", "Зайцева Галина Павловна"),
    ("г. Нижний Новгород", "Новгород", "Алюков Дмитрий Владимирович"),
    ("Володарский муниципальный округ", "Володарск", "Алюков Дмитрий Владимирович"),
    ("г.о.г.Дзержинск", "Дзержинск", "Алюков Дмитрий Владимирович"),
    ("Павловский муниципальный округ", "Павловск", "Кашин Юрий Александрович"),
    ("Богородский муниципальный округ", "Богородск", "Кашин Юрий Александрович"),
    ("г.о.г.Выкса", "Выкс", "Кашин Юрий Александрович"),
    ("Сосновский муниципальный округ", "Сосновск", "Кашин Юрий Александрович"),
    ("Вачский муниципальный округ", "Вачск", "Кашин Юрий Александрович"),
    ("м.о.Навашинский", "Наваш", "Кашин Юрий Александрович"),
    ("г.о.г.Кулебаки", "Кулебак", "Кашин Юрий Александрович"),
    ("Большемурашкинский муниципальный округ", "Большемурашк", "Зимин Дмитрий Валерьевич"),
    ("Бутурлинский муниципальный округ", "Бутурлинск", "Зимин Дмитрий Валерьевич"),
    ("м.о.Воротынский", "Воротын", "Зимин Дмитрий Валерьевич"),
    ("Княгининский муниципальный округ", "Княгин", "Зимин Дмитрий Валерьевич"),
    ("Лысковский муниципальный округ", "Лысков", "Зимин Дмитрий Валерьевич"),
    ("м.о.Перевозский", "Перевоз", "Зимин Дмитрий Валерьевич"),
    ("Сергачский муниципальный округ", "Сергач", "Зимин Дмитрий Валерьевич"),
    ("Спасский муниципальный округ", "Спасск", "Зимин Дмитрий Валерьевич"),
    ("г.о.г.Нижний Новгород, Кстовский район", "Кстов", "Зимин Дмитрий Валерьевич"),
    ("Дальнеконстантиновский муниципальный округ", "Дальнеконст", "Зимин Дмитрий Валерьевич"),
    ("Большеболдинский муниципальный округ", "Большеболдин", "Марушкин Николай Васильевич"),
    ("Гагинский муниципальный округ", "Гагинск", "Марушкин Николай Васильевич"),
    ("Краснооктябрьский муниципальный округ", "Краснооктябрь", "Марушкин Николай Васильевич"),
    ("Лукояновский муниципальный округ", "Лукоянов", "Марушкин Николай Васильевич"),
    ("м.о.г.Первомайск", "Первомай", "Марушкин Николай Васильевич"),
    ("Пильнинский муниципальный округ", "Пильн", "Марушкин Николай Васильевич"),
    ("Починковский муниципальный округ", "Починк", "Марушкин Николай Васильевич"),
    ("Сеченовский муниципальный округ", "Сеченов", "Марушкин Николай Васильевич"),
    ("Шатковский муниципальный округ", "Шатковск", "Марушкин Николай Васильевич"),
    ("Ардатовский муниципальный округ", "Ардатов", "Марушкин Николай Васильевич"),
    ("г.о.г. Саров", "Саров", "Марушкин Николай Васильевич"),
    ("г.о.г.Арзамас", "Арзамас", "Марушкин Николай Васильевич"),
    ("Вадский муниципальный округ", "Вадск", "Марушкин Николай Васильевич"),
    ("Вознесенский муниципальный округ", "Вознесенск", "Марушкин Николай Васильевич"),
    ("Дивеевский муниципальный округ", "Дивеев", "Марушкин Николай Васильевич"),
]


def _migrate_investmap_rf_manager_assignment_tables(conn):
    """Создаёт справочник муниципалитетов, назначения и проблемы сопоставления."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS investmap_rf_municipality_manager_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            municipality_name TEXT NOT NULL,
            municipality_normalized TEXT NOT NULL UNIQUE,
            manager_name TEXT NOT NULL,
            match_mode TEXT NOT NULL DEFAULT 'contains',
            is_active INTEGER NOT NULL DEFAULT 1,
            source TEXT NOT NULL DEFAULT 'imported',
            created_by_user_id INTEGER,
            created_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(created_by_user_id) REFERENCES users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_manager_rules_active
        ON investmap_rf_municipality_manager_rules(
            is_active,
            municipality_normalized
        );

        CREATE TABLE IF NOT EXISTS investmap_rf_card_manager_assignments (
            global_id INTEGER PRIMARY KEY,
            municipality_raw TEXT,
            municipality_normalized TEXT,
            manager_name TEXT,
            rule_id INTEGER,
            assignment_source TEXT NOT NULL,
            match_status TEXT NOT NULL,
            assigned_by_user_id INTEGER,
            updated_at_utc TEXT NOT NULL,
            FOREIGN KEY(rule_id)
                REFERENCES investmap_rf_municipality_manager_rules(id),
            FOREIGN KEY(assigned_by_user_id) REFERENCES users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_card_manager_assignments_manager
        ON investmap_rf_card_manager_assignments(manager_name, global_id);

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_card_manager_assignments_status
        ON investmap_rf_card_manager_assignments(match_status, global_id);

        CREATE TABLE IF NOT EXISTS investmap_rf_manager_match_issues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            global_id INTEGER NOT NULL,
            municipality_raw TEXT,
            municipality_normalized TEXT,
            issue_type TEXT NOT NULL,
            details TEXT,
            is_resolved INTEGER NOT NULL DEFAULT 0,
            resolved_by_user_id INTEGER,
            resolved_at_utc TEXT,
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL,
            FOREIGN KEY(resolved_by_user_id) REFERENCES users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_rf_manager_match_issues_open
        ON investmap_rf_manager_match_issues(
            is_resolved,
            issue_type,
            global_id
        );
        """
    )

    issue_index_names = {
        row["name"]
        for row in conn.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'index'
              AND tbl_name = 'investmap_rf_manager_match_issues'
            """
        ).fetchall()
    }

    if "idx_investmap_rf_manager_match_issues_open_unique" not in issue_index_names:
        conn.executescript(
            """
            CREATE TABLE investmap_rf_manager_match_issues_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                global_id INTEGER NOT NULL,
                municipality_raw TEXT,
                municipality_normalized TEXT,
                issue_type TEXT NOT NULL,
                details TEXT,
                is_resolved INTEGER NOT NULL DEFAULT 0,
                resolved_by_user_id INTEGER,
                resolved_at_utc TEXT,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                FOREIGN KEY(resolved_by_user_id) REFERENCES users(id)
            );

            INSERT INTO investmap_rf_manager_match_issues_new (
                id,
                global_id,
                municipality_raw,
                municipality_normalized,
                issue_type,
                details,
                is_resolved,
                resolved_by_user_id,
                resolved_at_utc,
                created_at_utc,
                updated_at_utc
            )
            SELECT
                id,
                global_id,
                municipality_raw,
                municipality_normalized,
                issue_type,
                details,
                is_resolved,
                resolved_by_user_id,
                resolved_at_utc,
                created_at_utc,
                updated_at_utc
            FROM investmap_rf_manager_match_issues;

            DROP TABLE investmap_rf_manager_match_issues;

            ALTER TABLE investmap_rf_manager_match_issues_new
            RENAME TO investmap_rf_manager_match_issues;

            CREATE INDEX idx_investmap_rf_manager_match_issues_open
            ON investmap_rf_manager_match_issues(
                is_resolved,
                issue_type,
                global_id
            );

            CREATE UNIQUE INDEX idx_investmap_rf_manager_match_issues_open_unique
            ON investmap_rf_manager_match_issues(
                global_id,
                municipality_normalized,
                issue_type
            )
            WHERE is_resolved = 0;
            """
        )

    conn.executemany(
        """
        INSERT INTO investmap_rf_municipality_manager_rules (
            municipality_name,
            municipality_normalized,
            manager_name,
            match_mode,
            is_active,
            source
        )
        VALUES (?, ?, ?, 'contains', 1, 'imported')
        ON CONFLICT(municipality_normalized) DO UPDATE SET
            municipality_name = excluded.municipality_name,
            manager_name = excluded.manager_name,
            match_mode = 'contains',
            is_active = 1,
            source = 'imported',
            updated_at_utc = CURRENT_TIMESTAMP
        """,
        _INVESTMAP_RF_MUNICIPALITY_MANAGER_RULES,
    )
