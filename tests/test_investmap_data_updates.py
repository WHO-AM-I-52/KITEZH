
"""Тесты сервисов модуля актуализации данных Инвесткарты (D1).

Работают на SQLite в памяти: схема берётся из
services.investmap_data_updates_migrations, рабочая БД не затрагивается.
Запуск: python -m pytest tests/test_investmap_data_updates.py
"""

import sqlite3

import pytest

from services.investmap_data_updates_bulk import (
    MAX_LETTER_NUMBER_LENGTH,
    apply_category_request,
    list_category_record_ids,
)
from services.investmap_data_updates_migrations import (
    migrate_investmap_data_updates,
)
from services.investmap_data_updates_service import resolve_record_status


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT
        );
        CREATE TABLE districts (
            id INTEGER PRIMARY KEY,
            name TEXT,
            is_active INTEGER NOT NULL DEFAULT 1
        );
        """
    )
    connection.execute("INSERT INTO users (id, username) VALUES (1, 'tester')")
    for district_id, name in ((1, "Район 1"), (2, "Район 2"), (3, "Район 3")):
        connection.execute(
            "INSERT INTO districts (id, name) VALUES (?, ?)",
            (district_id, name),
        )

    migrate_investmap_data_updates(connection)

    connection.execute(
        "INSERT INTO investmap_update_plan_runs (period_start, period_end) "
        "VALUES ('2026-01-01', '2026-03-31')"
    )
    connection.execute(
        "INSERT INTO investmap_update_plan_runs (period_start, period_end) "
        "VALUES ('2026-04-01', '2026-06-30')"
    )
    connection.commit()

    yield connection
    connection.close()


def _category_id(conn, code):
    return conn.execute(
        "SELECT id FROM investmap_update_categories WHERE code = ?",
        (code,),
    ).fetchone()["id"]


def _add_record(
    conn,
    plan_id,
    category_id,
    district_id,
    status="planned",
    request_number="",
):
    cursor = conn.execute(
        """
        INSERT INTO investmap_update_records (
            plan_run_id, category_id, source_type, district_id,
            source_name_snapshot, status, request_letter_number
        )
        VALUES (?, ?, 'district', ?, ?, ?, ?)
        """,
        (
            plan_id,
            category_id,
            district_id,
            f"Район {district_id}",
            status,
            request_number,
        ),
    )
    return cursor.lastrowid


def _row(conn, record_id):
    return conn.execute(
        "SELECT * FROM investmap_update_records WHERE id = ?",
        (record_id,),
    ).fetchone()


# --- resolve_record_status ---------------------------------------------


def test_positive_changes_force_sites_updated(conn):
    category = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, category, 1, status="response_received")

    assert resolve_record_status(
        conn, record_id, "response_received", 3
    ) == "sites_updated"


def test_zero_changes_unchanged_sites_updated_returns_to_response(conn):
    category = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, category, 1, status="sites_updated")

    assert resolve_record_status(
        conn, record_id, "sites_updated", 0
    ) == "response_received"


def test_zero_changes_manual_sites_updated_is_kept(conn):
    category = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, category, 1, status="response_received")

    assert resolve_record_status(
        conn, record_id, "sites_updated", 0
    ) == "sites_updated"


@pytest.mark.parametrize(
    "requested",
    ["planned", "request_sent", "response_received", "overdue"],
)
def test_zero_changes_keeps_requested_status(conn, requested):
    category = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, category, 1, status="planned")

    assert resolve_record_status(conn, record_id, requested, 0) == requested


def test_resolve_status_rejects_unknown_status(conn):
    category = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, category, 1)

    with pytest.raises(ValueError, match="Недопустимый статус"):
        resolve_record_status(conn, record_id, "done", 0)


@pytest.mark.parametrize("changes_count", [-1, "1", None, 1.5])
def test_resolve_status_rejects_invalid_changes_count(conn, changes_count):
    category = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, category, 1)

    with pytest.raises(ValueError, match="Количество изменений"):
        resolve_record_status(conn, record_id, "planned", changes_count)


def test_resolve_status_rejects_missing_record(conn):
    with pytest.raises(ValueError, match="не найдена"):
        resolve_record_status(conn, 9999, "planned", 0)


# --- apply_category_request --------------------------------------------


def test_apply_sets_number_in_all_rows_of_category_only(conn):
    sites = _category_id(conn, "investment_sites")
    analytics = _category_id(conn, "regional_analytics")
    ids = [_add_record(conn, 1, sites, d) for d in (1, 2, 3)]
    other_category = _add_record(conn, 1, analytics, 1)
    other_plan = _add_record(conn, 2, sites, 1)

    result = apply_category_request(conn, 1, sites, "01-02/123", 1)

    assert result["record_ids"] == ids
    for record_id in ids:
        assert _row(conn, record_id)["request_letter_number"] == "01-02/123"
        assert _row(conn, record_id)["updated_by_user_id"] == 1
    assert _row(conn, other_category)["request_letter_number"] == ""
    assert _row(conn, other_category)["status"] == "planned"
    assert _row(conn, other_plan)["request_letter_number"] == ""
    assert _row(conn, other_plan)["status"] == "planned"


def test_apply_changes_only_planned_status(conn):
    sites = _category_id(conn, "investment_sites")
    planned = _add_record(conn, 1, sites, 1, status="planned")
    others = {
        status: _add_record(conn, 1, sites, district, status=status)
        for district, status in (
            (2, "request_sent"),
            (3, "response_received"),
        )
    }
    others["sites_updated"] = conn.execute(
        """
        INSERT INTO investmap_update_records (
            plan_run_id, category_id, source_type, district_id,
            source_name_snapshot, status
        )
        VALUES (1, ?, 'district', 1, 'Район 1 (доп.)', 'sites_updated')
        """,
        (sites,),
    ).lastrowid
    others["overdue"] = conn.execute(
        """
        INSERT INTO investmap_update_records (
            plan_run_id, category_id, source_type, district_id,
            source_name_snapshot, status
        )
        VALUES (1, ?, 'district', 2, 'Район 2 (доп.)', 'overdue')
        """,
        (sites,),
    ).lastrowid

    result = apply_category_request(conn, 1, sites, "N-1", None)

    assert result["status_changed_count"] == 1
    assert _row(conn, planned)["status"] == "request_sent"
    for status, record_id in others.items():
        assert _row(conn, record_id)["status"] == status


def test_apply_overwrites_existing_numbers(conn):
    sites = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, sites, 1, request_number="OLD-1")

    apply_category_request(conn, 1, sites, "NEW-2", 1)

    assert _row(conn, record_id)["request_letter_number"] == "NEW-2"


def test_apply_strips_number_and_allows_missing_author(conn):
    sites = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, sites, 1)

    apply_category_request(conn, 1, sites, "  N-5  ", None)

    row = _row(conn, record_id)
    assert row["request_letter_number"] == "N-5"
    assert row["updated_by_user_id"] is None


@pytest.mark.parametrize("number", ["", "   ", None])
def test_apply_rejects_empty_number(conn, number):
    sites = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, sites, 1)

    with pytest.raises(ValueError, match="Укажите исходящий номер"):
        apply_category_request(conn, 1, sites, number, 1)

    assert _row(conn, record_id)["status"] == "planned"
    assert _row(conn, record_id)["request_letter_number"] == ""


def test_apply_number_length_limit(conn):
    sites = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, sites, 1)

    apply_category_request(conn, 1, sites, "x" * MAX_LETTER_NUMBER_LENGTH, 1)
    assert len(_row(conn, record_id)["request_letter_number"]) == 255

    with pytest.raises(ValueError, match="слишком длинный"):
        apply_category_request(
            conn, 1, sites, "x" * (MAX_LETTER_NUMBER_LENGTH + 1), 1
        )


def test_apply_rejects_empty_category(conn):
    sites = _category_id(conn, "investment_sites")

    with pytest.raises(ValueError, match="нет строк"):
        apply_category_request(conn, 1, sites, "N-1", 1)


def test_apply_rejects_unknown_author_without_changes(conn):
    sites = _category_id(conn, "investment_sites")
    record_id = _add_record(conn, 1, sites, 1)

    with pytest.raises(ValueError, match="не найден"):
        apply_category_request(conn, 1, sites, "N-1", 999)

    assert _row(conn, record_id)["status"] == "planned"
    assert _row(conn, record_id)["request_letter_number"] == ""


def test_list_category_record_ids_is_scoped_and_sorted(conn):
    sites = _category_id(conn, "investment_sites")
    analytics = _category_id(conn, "regional_analytics")
    first = _add_record(conn, 1, sites, 1)
    second = _add_record(conn, 1, sites, 2)
    _add_record(conn, 1, analytics, 1)
    _add_record(conn, 2, sites, 1)

    assert list_category_record_ids(conn, 1, sites) == [first, second]
