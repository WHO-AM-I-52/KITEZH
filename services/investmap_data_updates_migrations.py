"""
Миграции для модуля «Актуализация данных Инвесткарты».

Модуль хранит:
- категории (слои) актуализации;
- внешние организации — поставщики данных;
- матрицу получателей по категориям;
- квартальные планы и их строки;
- документы запросов и ответов.

Фактическое выполнение миграции подключается отдельно из migrations.py.
"""

from __future__ import annotations

import sqlite3


UPDATE_CATEGORIES = [
    ("regional_analytics", "Аналитика региона", 10),
    ("business_environment", "Деловое окружение", 20),
    ("investment_sites", "Инвест-площадки", 30),
    ("investment_proposals", "Инвест-предложения", 40),
    ("cultural_heritage", "ОКН", 50),
    ("minerals", "Полезные ископаемые", 60),
    ("regional_support_measures", "Региональные меры поддержки", 70),
]


UPDATE_ORGANIZATIONS = [
    "АО «Корпорация развития Нижегородской области»",
    "АНО «АСИРИС»",
    "ДОМ.РФ",
    "Министерство сельского хозяйства и продовольственных ресурсов Нижегородской области",
    "Министерство спорта Нижегородской области",
    "Министерство туризма и промыслов Нижегородской области",
    "Министерство промышленности, торговли и предпринимательства Нижегородской области",
    "Министерство цифрового развития и связи Нижегородской области",
    "Министерство экономического развития и инвестиций Нижегородской области",
    "Министерство экологии и природных ресурсов Нижегородской области",
    "Министерство энергетики и жилищно-коммунального хозяйства Нижегородской области",
    "Управление государственной охраны объектов культурного наследия Нижегородской области",
]


CATEGORY_ORGANIZATION_RULES = {
    "regional_analytics": [
        "Министерство экономического развития и инвестиций Нижегородской области",
        "АО «Корпорация развития Нижегородской области»",
    ],
    "business_environment": [
        "Министерство промышленности, торговли и предпринимательства Нижегородской области",
    ],
    "investment_proposals": [
        "АО «Корпорация развития Нижегородской области»",
    ],
    "cultural_heritage": [
        "АНО «АСИРИС»",
        "Управление государственной охраны объектов культурного наследия Нижегородской области",
        "ДОМ.РФ",
    ],
    "minerals": [
        "Министерство экологии и природных ресурсов Нижегородской области",
    ],
    "regional_support_measures": [
        "Министерство сельского хозяйства и продовольственных ресурсов Нижегородской области",
        "Министерство экономического развития и инвестиций Нижегородской области",
        "Министерство спорта Нижегородской области",
        "Министерство цифрового развития и связи Нижегородской области",
        "Министерство промышленности, торговли и предпринимательства Нижегородской области",
        "Министерство туризма и промыслов Нижегородской области",
        "Министерство энергетики и жилищно-коммунального хозяйства Нижегородской области",
        "Управление государственной охраны объектов культурного наследия Нижегородской области",
    ],
}

_RECORD_COLUMNS = (
    "id, plan_run_id, category_id, source_type, district_id, "
    "organization_id, source_name_snapshot, request_letter_number, "
    "response_letter_number, changes_count, status, note, "
    "created_by_user_id, updated_by_user_id, created_at, updated_at"
)


def _migrate_update_documents_allow_other(
    conn: sqlite3.Connection,
) -> None:
    """Расширяет допустимые типы документов для уже созданной таблицы."""
    row = conn.execute(
        """
        SELECT sql
        FROM sqlite_master
        WHERE type = 'table'
          AND name = 'investmap_update_documents'
        """
    ).fetchone()

    if row is None:
        return

    table_sql = (row[0] or "").lower()
    if "'other'" in table_sql:
        return

    conn.execute("SAVEPOINT investmap_update_documents_rebuild")
    try:
        conn.execute(
            """
            CREATE TABLE investmap_update_documents_rebuilt (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                record_id INTEGER NOT NULL,
                document_type TEXT NOT NULL
                    CHECK (
                        document_type IN ('request', 'response', 'other')
                    ),
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL UNIQUE,
                uploaded_by_user_id INTEGER,
                uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(record_id) REFERENCES investmap_update_records(id)
                    ON DELETE CASCADE,
                FOREIGN KEY(uploaded_by_user_id) REFERENCES users(id)
            )
            """
        )

        conn.execute(
            """
            INSERT INTO investmap_update_documents_rebuilt (
                id,
                record_id,
                document_type,
                original_name,
                stored_name,
                uploaded_by_user_id,
                uploaded_at
            )
            SELECT
                id,
                record_id,
                document_type,
                original_name,
                stored_name,
                uploaded_by_user_id,
                uploaded_at
            FROM investmap_update_documents
            """
        )

        conn.execute("DROP TABLE investmap_update_documents")

        conn.execute(
            """
            ALTER TABLE investmap_update_documents_rebuilt
            RENAME TO investmap_update_documents
            """
        )

        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_investmap_update_documents_record
            ON investmap_update_documents(record_id, document_type)
            """
        )
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT investmap_update_documents_rebuild")
        conn.execute("RELEASE SAVEPOINT investmap_update_documents_rebuild")
        raise
    else:
        conn.execute("RELEASE SAVEPOINT investmap_update_documents_rebuild")


def _migrate_update_records_allow_sites_updated(
    conn: sqlite3.Connection,
) -> None:
    """
    Добавляет статус sites_updated в CHECK таблицы строк актуализации.

    SQLite не позволяет изменить CHECK у существующей таблицы,
    поэтому таблица пересобирается в одной транзакции (SAVEPOINT).
    Если PRAGMA foreign_keys включён, DROP TABLE мог бы каскадно удалить
    документы, поэтому они предварительно копируются в временную таблицу
    и восстанавливаются после пересборки.
    """
    row = conn.execute(
        """
        SELECT sql
        FROM sqlite_master
        WHERE type = 'table'
          AND name = 'investmap_update_records'
        """
    ).fetchone()

    if row is None:
        return

    table_sql = (row[0] or "").lower()
    if "'sites_updated'" in table_sql:
        return

    foreign_keys_on = bool(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    records_before = conn.execute(
        "SELECT COUNT(*) FROM investmap_update_records"
    ).fetchone()[0]
    documents_before = conn.execute(
        "SELECT COUNT(*) FROM investmap_update_documents"
    ).fetchone()[0]

    conn.execute("SAVEPOINT investmap_update_records_rebuild")
    try:
        if foreign_keys_on:
            conn.execute(
                "DROP TABLE IF EXISTS temp.investmap_update_documents_backup"
            )
            conn.execute(
                """
                CREATE TEMP TABLE investmap_update_documents_backup AS
                SELECT * FROM investmap_update_documents
                """
            )

        conn.execute("DROP TABLE IF EXISTS investmap_update_records_rebuilt")
        conn.execute(
            """
            CREATE TABLE investmap_update_records_rebuilt (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_run_id INTEGER NOT NULL,
                category_id INTEGER NOT NULL,
                source_type TEXT NOT NULL
                    CHECK (source_type IN ('district', 'organization')),
                district_id INTEGER,
                organization_id INTEGER,
                source_name_snapshot TEXT NOT NULL,
                request_letter_number TEXT NOT NULL DEFAULT '',
                response_letter_number TEXT NOT NULL DEFAULT '',
                changes_count INTEGER NOT NULL DEFAULT 0
                    CHECK (changes_count >= 0),
                status TEXT NOT NULL DEFAULT 'planned'
                    CHECK (
                        status IN (
                            'planned',
                            'request_sent',
                            'response_received',
                            'sites_updated',
                            'no_changes',
                            'overdue'
                        )
                    ),
                note TEXT NOT NULL DEFAULT '',
                created_by_user_id INTEGER,
                updated_by_user_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(plan_run_id)
                    REFERENCES investmap_update_plan_runs(id),
                FOREIGN KEY(category_id)
                    REFERENCES investmap_update_categories(id),
                FOREIGN KEY(district_id) REFERENCES districts(id),
                FOREIGN KEY(organization_id)
                    REFERENCES investmap_update_organizations(id),
                FOREIGN KEY(created_by_user_id) REFERENCES users(id),
                FOREIGN KEY(updated_by_user_id) REFERENCES users(id),
                CHECK (
                    (source_type = 'district'
                        AND district_id IS NOT NULL
                        AND organization_id IS NULL)
                    OR
                    (source_type = 'organization'
                        AND organization_id IS NOT NULL
                        AND district_id IS NULL)
                ),
                UNIQUE(plan_run_id, category_id, source_type, source_name_snapshot)
            )
            """
        )
        conn.execute(
            f"""
            INSERT INTO investmap_update_records_rebuilt ({_RECORD_COLUMNS})
            SELECT {_RECORD_COLUMNS}
            FROM investmap_update_records
            """
        )
        conn.execute("DROP TABLE investmap_update_records")
        conn.execute(
            """
            ALTER TABLE investmap_update_records_rebuilt
            RENAME TO investmap_update_records
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_investmap_update_records_plan_category
            ON investmap_update_records(plan_run_id, category_id)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_investmap_update_records_source
            ON investmap_update_records(source_type, district_id, organization_id)
            """
        )

        if foreign_keys_on:
            conn.execute(
                """
                INSERT OR IGNORE INTO investmap_update_documents
                SELECT * FROM temp.investmap_update_documents_backup
                """
            )
            conn.execute(
                "DROP TABLE temp.investmap_update_documents_backup"
            )

        records_after = conn.execute(
            "SELECT COUNT(*) FROM investmap_update_records"
        ).fetchone()[0]
        documents_after = conn.execute(
            "SELECT COUNT(*) FROM investmap_update_documents"
        ).fetchone()[0]
        if records_after != records_before or documents_after != documents_before:
            raise RuntimeError(
                "Миграция investmap_update_records: число записей не совпало "
                f"(строки: {records_before}->{records_after}, "
                f"документы: {documents_before}->{documents_after})"
            )
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT investmap_update_records_rebuild")
        conn.execute("RELEASE SAVEPOINT investmap_update_records_rebuild")
        raise
    else:
        conn.execute("RELEASE SAVEPOINT investmap_update_records_rebuild")


def migrate_investmap_data_updates(conn: sqlite3.Connection) -> None:
    """Создаёт схему и начальные данные модуля актуализации Инвесткарты."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS investmap_update_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS investmap_update_organizations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS investmap_update_recipient_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category_id INTEGER NOT NULL,
            recipient_mode TEXT NOT NULL
                CHECK (recipient_mode IN ('all_districts', 'organization')),
            organization_id INTEGER,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(category_id) REFERENCES investmap_update_categories(id),
            FOREIGN KEY(organization_id) REFERENCES investmap_update_organizations(id),
            CHECK (
                (recipient_mode = 'all_districts' AND organization_id IS NULL)
                OR
                (recipient_mode = 'organization' AND organization_id IS NOT NULL)
            ),
            UNIQUE(category_id, recipient_mode, organization_id)
        );

        CREATE TABLE IF NOT EXISTS investmap_update_plan_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            period_start TEXT NOT NULL,
            period_end TEXT NOT NULL,
            created_by_user_id INTEGER,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (date(period_start) <= date(period_end)),
            FOREIGN KEY(created_by_user_id) REFERENCES users(id),
            UNIQUE(period_start, period_end)
        );

        CREATE TABLE IF NOT EXISTS investmap_update_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_run_id INTEGER NOT NULL,
            category_id INTEGER NOT NULL,
            source_type TEXT NOT NULL
                CHECK (source_type IN ('district', 'organization')),
            district_id INTEGER,
            organization_id INTEGER,
            source_name_snapshot TEXT NOT NULL,
            request_letter_number TEXT NOT NULL DEFAULT '',
            response_letter_number TEXT NOT NULL DEFAULT '',
            changes_count INTEGER NOT NULL DEFAULT 0
                CHECK (changes_count >= 0),
            status TEXT NOT NULL DEFAULT 'planned'
                CHECK (
                    status IN (
                        'planned',
                        'request_sent',
                        'response_received',
                        'sites_updated',
                        'no_changes',
                        'overdue'
                    )
                ),
            note TEXT NOT NULL DEFAULT '',
            created_by_user_id INTEGER,
            updated_by_user_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(plan_run_id) REFERENCES investmap_update_plan_runs(id),
            FOREIGN KEY(category_id) REFERENCES investmap_update_categories(id),
            FOREIGN KEY(district_id) REFERENCES districts(id),
            FOREIGN KEY(organization_id) REFERENCES investmap_update_organizations(id),
            FOREIGN KEY(created_by_user_id) REFERENCES users(id),
            FOREIGN KEY(updated_by_user_id) REFERENCES users(id),
            CHECK (
                (source_type = 'district'
                    AND district_id IS NOT NULL
                    AND organization_id IS NULL)
                OR
                (source_type = 'organization'
                    AND organization_id IS NOT NULL
                    AND district_id IS NULL)
            ),
            UNIQUE(plan_run_id, category_id, source_type, source_name_snapshot)
        );

        CREATE TABLE IF NOT EXISTS investmap_update_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            record_id INTEGER NOT NULL,
            document_type TEXT NOT NULL
                CHECK (document_type IN ('request', 'response', 'other')),
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL UNIQUE,
            uploaded_by_user_id INTEGER,
            uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(record_id) REFERENCES investmap_update_records(id)
                ON DELETE CASCADE,
            FOREIGN KEY(uploaded_by_user_id) REFERENCES users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_investmap_update_categories_active
        ON investmap_update_categories(is_active, sort_order, name);

        CREATE INDEX IF NOT EXISTS idx_investmap_update_organizations_active
        ON investmap_update_organizations(is_active, name);

        CREATE INDEX IF NOT EXISTS idx_investmap_update_recipient_rules_category
        ON investmap_update_recipient_rules(category_id, is_active);

        CREATE INDEX IF NOT EXISTS idx_investmap_update_plan_runs_period
        ON investmap_update_plan_runs(period_start, period_end);

        CREATE INDEX IF NOT EXISTS idx_investmap_update_records_plan_category
        ON investmap_update_records(plan_run_id, category_id);

        CREATE INDEX IF NOT EXISTS idx_investmap_update_records_source
        ON investmap_update_records(source_type, district_id, organization_id);

        CREATE INDEX IF NOT EXISTS idx_investmap_update_documents_record
        ON investmap_update_documents(record_id, document_type);
        """
    )

    for code, name, sort_order in UPDATE_CATEGORIES:
        conn.execute(
            """
            INSERT INTO investmap_update_categories (
                code, name, sort_order, is_active
            )
            VALUES (?, ?, ?, 1)
            ON CONFLICT(code) DO UPDATE SET
                name = excluded.name,
                sort_order = excluded.sort_order,
                updated_at = CURRENT_TIMESTAMP
            """,
            (code, name, sort_order),
        )

    for name in UPDATE_ORGANIZATIONS:
        conn.execute(
            """
            INSERT INTO investmap_update_organizations (name, is_active)
            VALUES (?, 1)
            ON CONFLICT(name) DO NOTHING
            """,
            (name,),
        )

    category_ids = {
        row["code"]: row["id"]
        for row in conn.execute(
            """
            SELECT id, code
            FROM investmap_update_categories
            """
        ).fetchall()
    }

    organization_ids = {
        row["name"]: row["id"]
        for row in conn.execute(
            """
            SELECT id, name
            FROM investmap_update_organizations
            """
        ).fetchall()
    }

    investment_sites_category_id = category_ids["investment_sites"]
    existing_all_districts_rule = conn.execute(
        """
        SELECT id
        FROM investmap_update_recipient_rules
        WHERE category_id = ?
          AND recipient_mode = 'all_districts'
          AND organization_id IS NULL
        """,
        (investment_sites_category_id,),
    ).fetchone()

    if existing_all_districts_rule is None:
        conn.execute(
            """
            INSERT INTO investmap_update_recipient_rules (
                category_id, recipient_mode, organization_id, is_active
            )
            VALUES (?, 'all_districts', NULL, 1)
            """,
            (investment_sites_category_id,),
        )

    for category_code, organization_names in CATEGORY_ORGANIZATION_RULES.items():
        category_id = category_ids[category_code]
        for organization_name in organization_names:
            conn.execute(
                """
                INSERT INTO investmap_update_recipient_rules (
                    category_id, recipient_mode, organization_id, is_active
                )
                VALUES (?, 'organization', ?, 1)
                ON CONFLICT(category_id, recipient_mode, organization_id)
                DO NOTHING
                """,
                (category_id, organization_ids[organization_name]),
            )

    _migrate_update_documents_allow_other(conn)
    _migrate_update_records_allow_sites_updated(conn)
