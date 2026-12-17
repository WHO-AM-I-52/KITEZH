# -*- coding: utf-8 -*-
"""Тесты маршрутов актуализации Инвесткарты (D2.3): сохранение строки,
документы, откат при ошибках (R1, R2).

Фикстура env и помощники — в tests/investmap_updates_testkit.py.
Запуск: python -m pytest tests/test_investmap_updates_routes_save.py
"""
import sqlite3

import pytest

from investmap_updates_testkit import (  # noqa: F401
    docs,
    env,
    follow,
    html_of,
    login,
    rec,
    save,
    sql,
    updates_routes,
    upload_file,
)


def test_save_redirects_back_and_sets_auto_status(env):
    login(env)
    rid = env.recs[0]
    response = save(
        env, rid, status="response_received", changes_count="2",
        request_letter_number="ИСХ-1", response_letter_number="ВХ-1",
        note="ок",
    )
    location = response.headers["Location"]
    assert response.status_code == 302
    assert f"/investmap/updates/{env.plan_id}" in location
    assert f"category={env.cat}" in location
    assert location.endswith(f"#record-{rid}")

    row = rec(env, rid)
    assert row["status"] == "sites_updated"
    assert row["changes_count"] == 2
    assert row["request_letter_number"] == "ИСХ-1"
    assert row["response_letter_number"] == "ВХ-1"
    assert row["note"] == "ок"
    assert row["updated_by_user_id"] == env.user_id

    html = follow(env, response)
    assert "Строка актуализации сохранена." in html
    assert "Статус автоматически изменён на «Площадки обновлены»." in html


def test_zero_changes_returns_sites_updated_to_response_received(env):
    login(env)
    rid = env.recs[0]
    sql(env, "UPDATE investmap_update_records SET status='sites_updated'"
        " WHERE id=?", (rid,))
    response = save(env, rid, status="sites_updated", changes_count="0")
    assert rec(env, rid)["status"] == "response_received"
    assert "изменён на «Получен ответ»" in follow(env, response)


def test_manual_sites_updated_with_zero_changes_is_kept(env):
    login(env)
    rid = env.recs[0]
    response = save(env, rid, status="sites_updated", changes_count="0")
    assert rec(env, rid)["status"] == "sites_updated"
    assert "Статус автоматически изменён" not in follow(env, response)


def test_save_with_document_and_download(env):
    login(env)
    rid = env.recs[0]
    response = save(env, rid, document_type="request",
                    document=upload_file(b"REQ-DATA"))
    assert response.status_code == 302
    assert "документ загружен" in follow(env, response)

    doc = docs(env)[0]
    assert doc["record_id"] == rid and doc["document_type"] == "request"
    assert doc["original_name"] == "request.docx"
    assert (env.uploads / doc["stored_name"]).read_bytes() == b"REQ-DATA"

    login(env, manage=False)
    url = f"/investmap/updates/documents/{doc['id']}/download"
    download = env.client.get(url)
    body = download.get_data()
    download.close()
    assert download.status_code == 200 and body == b"REQ-DATA"
    assert env.client.get(
        "/investmap/updates/documents/999999/download"
    ).status_code == 404
    (env.uploads / doc["stored_name"]).unlink()
    assert env.client.get(url).status_code == 404


@pytest.mark.parametrize("fields, message", [
    ({"status": "bogus"}, "Недопустимый статус"),
    ({"changes_count": "-1"}, "Проверьте данные строки."),
    ({"document_type": ""}, "Недопустимый тип документа"),
])
def test_invalid_save_changes_nothing(env, fields, message):
    login(env)
    rid = env.recs[0]
    payload = {
        "request_letter_number": "X-1", "changes_count": "3",
        "document_type": "request", **fields,
    }
    response = save(env, rid, document=upload_file(), **payload)
    assert response.status_code == 302
    row = rec(env, rid)
    assert row["status"] == "planned" and row["changes_count"] == 0
    assert row["request_letter_number"] == ""
    assert docs(env) == [] and list(env.uploads.iterdir()) == []
    assert message in follow(env, response)


def test_unsafe_file_name_is_rejected_before_any_change(env):
    login(env)
    rid = env.recs[0]
    response = save(env, rid, status="request_sent", document_type="request",
                    document=upload_file(name="***"))
    assert response.status_code == 302
    assert rec(env, rid)["status"] == "planned"
    assert docs(env) == [] and list(env.uploads.iterdir()) == []
    assert "Недопустимое имя файла." in follow(env, response)


def test_bad_plan_id_is_400(env):
    login(env)
    assert save(env, env.recs[0], plan_id="x").status_code == 400


@pytest.mark.parametrize("error", [
    sqlite3.OperationalError("database is locked"),
    RuntimeError("boom"),
])
def test_database_error_rolls_back_and_removes_file(env, monkeypatch, error):
    login(env)

    def broken(*args, **kwargs):
        raise error

    monkeypatch.setattr(updates_routes, "add_record_document", broken)
    rid = env.recs[0]
    response = save(env, rid, changes_count="5", request_letter_number="X-1",
                    document_type="request", document=upload_file())
    assert response.status_code == 302
    row = rec(env, rid)
    assert row["changes_count"] == 0 and row["status"] == "planned"
    assert row["request_letter_number"] == ""
    assert docs(env) == [] and list(env.uploads.iterdir()) == []
    assert str(error) in follow(env, response)


def test_separate_document_upload_route(env):
    login(env)
    url = f"/investmap/updates/records/{env.recs[0]}/documents"
    form = {"plan_id": str(env.plan_id), "document_type": "other"}

    response = env.client.post(
        url, data={**form, "document": upload_file()},
        content_type="multipart/form-data", follow_redirects=True,
    )
    assert "Документ загружен." in html_of(response)
    assert len(docs(env)) == 1

    response = env.client.post(url, data=form, follow_redirects=True)
    assert "Выберите файл для загрузки." in html_of(response)

    response = env.client.post(
        url, data={**form, "document_type": "zzz", "document": upload_file()},
        content_type="multipart/form-data", follow_redirects=True,
    )
    assert "Недопустимый тип документа" in html_of(response)
    assert len(docs(env)) == 1 and len(list(env.uploads.iterdir())) == 1
