# -*- coding: utf-8 -*-
"""Тесты маршрутов актуализации Инвесткарты (D2.4): общий запрос по
категории плана (E2).

Фикстура env и помощники — в tests/investmap_updates_testkit.py.
Запуск: python -m pytest tests/test_investmap_updates_routes_bulk.py
"""
import sqlite3

import pytest

from investmap_updates_testkit import (  # noqa: F401
    docs,
    env,
    html_of,
    login,
    sql,
    updates_routes,
    upload_file,
)

CAT_URL = "/investmap/updates/plans/{plan}/categories/{cat}/request"


def post_request(env, url=None, document=None, **form):
    data = {"request_letter_number": "N-1", **form}
    if document is not None:
        data["document"] = document
    return env.client.post(
        url or env.cat_url, data=data, content_type="multipart/form-data"
    )


def plan_html(env):
    return html_of(env.client.get(env.plan_url))


def assert_untouched(env):
    rows = sql(
        env, "SELECT status, request_letter_number"
        " FROM investmap_update_records",
    )
    assert {r["status"] for r in rows} == {"planned"}
    assert {r["request_letter_number"] for r in rows} == {""}
    assert docs(env) == [] and list(env.uploads.iterdir()) == []


def test_category_request_updates_only_that_category(env):
    login(env)
    sql(env, "UPDATE investmap_update_records SET status='response_received'"
        " WHERE id=?", (env.recs[1],))
    response = post_request(
        env, request_letter_number="  ИСХ-77  ", category="all"
    )
    location = response.headers["Location"]
    assert response.status_code == 302
    assert "category=all" in location and "#" not in location

    rows = {r["id"]: r for r in sql(
        env, "SELECT * FROM investmap_update_records")}
    for rid in env.recs:
        assert rows[rid]["request_letter_number"] == "ИСХ-77"
        assert rows[rid]["updated_by_user_id"] == env.user_id
    assert [rows[rid]["status"] for rid in env.recs] == [
        "request_sent", "response_received", "request_sent",
    ]
    assert rows[env.other_rec]["status"] == "planned"
    assert rows[env.other_rec]["request_letter_number"] == ""
    assert docs(env) == []

    html = plan_html(env)
    assert "Общий запрос сохранён для 3 строк" in html
    assert "установлен у 2." in html
    assert "Документ добавлен в каждую строку." not in html


def test_category_request_copies_file_to_every_row(env):
    login(env)
    post_request(
        env, request_letter_number="N-5", document=upload_file(b"BULK")
    )
    documents = docs(env)
    assert {d["record_id"] for d in documents} == set(env.recs)
    assert {d["document_type"] for d in documents} == {"request"}
    assert {d["original_name"] for d in documents} == {"request.docx"}
    assert len({d["stored_name"] for d in documents}) == 3
    stored = sorted(p.read_bytes() for p in env.uploads.iterdir())
    assert stored == [b"BULK"] * 3
    assert "Документ добавлен в каждую строку." in plan_html(env)


def test_unknown_category_argument_falls_back_to_route_category(env):
    login(env)
    response = post_request(env, category="abc")
    assert f"category={env.cat}" in response.headers["Location"]


def test_unsafe_file_name_is_rejected(env):
    login(env)
    response = post_request(env, document=upload_file(name="***"))
    assert response.status_code == 302
    assert_untouched(env)
    assert "Недопустимое имя файла." in plan_html(env)


@pytest.mark.parametrize("url, form, message", [
    (CAT_URL, {"request_letter_number": "   "},
     "Укажите исходящий номер запроса."),
    (CAT_URL, {"request_letter_number": "x" * 256}, "слишком длинный"),
    (CAT_URL.replace("{cat}", "999999"), {},
     "В плане нет строк этой категории."),
    (CAT_URL.replace("{plan}", "999999"), {},
     "План актуализации не найден."),
])
def test_invalid_category_request_changes_nothing(env, url, form, message):
    login(env)
    url = url.format(plan=env.plan_id, cat=env.cat)
    response = post_request(
        env, url=url, document=upload_file(), **form
    )
    assert response.status_code == 302
    assert_untouched(env)
    assert message in plan_html(env)


def test_failure_on_second_document_rolls_back_everything(env, monkeypatch):
    login(env)
    original = updates_routes.add_record_document
    calls = []

    def flaky(db, **kwargs):
        calls.append(kwargs["record_id"])
        if len(calls) == 2:
            raise sqlite3.OperationalError("database is locked")
        return original(db, **kwargs)

    monkeypatch.setattr(updates_routes, "add_record_document", flaky)
    response = post_request(env, document=upload_file(b"BULK"))
    assert response.status_code == 302
    assert len(calls) == 2
    assert_untouched(env)
    assert "database is locked" in plan_html(env)
