# -*- coding: utf-8 -*-
"""Тесты маршрутов актуализации Инвесткарты (D2.2): доступ, страница плана,
выгрузка XLSX, создание плана.

Фикстура env и помощники — в tests/investmap_updates_testkit.py.
Запуск: python -m pytest tests/test_investmap_updates_routes_access.py
"""
import io
import re

from investmap_updates_testkit import (  # noqa: F401
    active_tab,
    env,
    html_of,
    login,
    save,
    sql,
)

XLSX_MIMETYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


# --- доступ ---------------------------------------------------------------


def test_anonymous_is_redirected(env):
    assert env.client.get(env.plan_url).status_code == 302
    assert env.client.post(env.cat_url).status_code == 302


def test_no_permission_gets_403(env):
    login(env, view=False, manage=False)
    for url in (env.list_url, env.plan_url, env.export_url):
        assert env.client.get(url).status_code == 403
    assert save(env, env.recs[0]).status_code == 403
    assert env.client.post(env.cat_url).status_code == 403
    assert env.client.post("/investmap/updates/plans").status_code == 403


def test_view_only_user_has_no_modals_and_cannot_write(env):
    login(env, manage=False)
    response = env.client.get(env.plan_url)
    html = html_of(response)
    assert response.status_code == 200
    assert "data-update-record-category" in html
    assert "editRecordModal" not in html
    assert "categoryRequestModal" not in html
    assert save(env, env.recs[0], status="request_sent").status_code == 403
    response = env.client.post(
        env.cat_url, data={"request_letter_number": "N-1"}
    )
    assert response.status_code == 403
    status = sql(
        env, "SELECT status FROM investmap_update_records WHERE id=?",
        (env.recs[0],),
    )[0]["status"]
    assert status == "planned"
    response = env.client.post(
        "/investmap/updates/plans", data={"period_label": "01.01.2027-31.03.2027"}
    )
    assert response.status_code == 403


def test_manager_sees_modals_and_admin_bypasses_permissions(env):
    for kwargs in ({}, {"view": False, "manage": False, "role": "admin"}):
        login(env, **kwargs)
        html = html_of(env.client.get(env.plan_url))
        for rid in env.recs:
            assert f'id="editRecordModal{rid}"' in html
        assert f'id="categoryRequestModal{env.cat}"' in html


def test_unknown_plan_is_404(env):
    login(env)
    assert env.client.get("/investmap/updates/999999").status_code == 404
    assert env.client.get(
        "/investmap/updates/plans/999999/export"
    ).status_code == 404


# --- страница плана (R5) ----------------------------------------------------


def test_active_category_comes_from_query(env):
    login(env)
    assert active_tab(html_of(env.client.get(env.plan_url))) == "all"

    html = html_of(env.client.get(f"{env.plan_url}?category={env.cat}"))
    assert active_tab(html) == str(env.cat)
    assert re.search(rf'id="record-{env.other_rec}"\s+class="d-none"', html)
    assert re.search(rf'id="record-{env.recs[0]}"\s+class=""', html)

    for bad in ("999999", "abc", ""):
        html = html_of(env.client.get(f"{env.plan_url}?category={bad}"))
        assert active_tab(html) == "all"


def test_status_sort_order_is_rendered(env):
    login(env)
    sql(
        env,
        "UPDATE investmap_update_records SET status='sites_updated'"
        " WHERE id=?",
        (env.recs[0],),
    )
    html = html_of(env.client.get(env.plan_url))
    assert 'data-sort-status="4"' in html
    assert 'data-sort-status="0"' in html


# --- выгрузка ------------------------------------------------------------------


def test_export_returns_xlsx_for_view_only_user(env):
    import openpyxl

    login(env, manage=False)
    response = env.client.get(env.export_url)
    assert response.status_code == 200
    assert response.mimetype == XLSX_MIMETYPE
    workbook = openpyxl.load_workbook(io.BytesIO(response.get_data()))
    assert workbook.sheetnames


# --- создание плана -----------------------------------------------------------


def test_create_plan_then_duplicate_then_bad_period(env):
    login(env)
    form = {"period_label": "01.01.2027-31.03.2027"}

    response = env.client.post(
        "/investmap/updates/plans", data=form, follow_redirects=True
    )
    assert "План актуализации создан." in html_of(response)
    created = sql(
        env,
        "SELECT id FROM investmap_update_plan_runs"
        " WHERE period_start='2027-01-01'",
    )
    assert len(created) == 1
    records = sql(
        env,
        "SELECT COUNT(*) AS n FROM investmap_update_records"
        " WHERE plan_run_id=?",
        (created[0]["id"],),
    )[0]["n"]
    assert records > 0

    response = env.client.post(
        "/investmap/updates/plans", data=form, follow_redirects=True
    )
    assert "План за этот период уже существует." in html_of(response)

    response = env.client.post(
        "/investmap/updates/plans", data={"period_label": "abc"}
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/investmap/updates")
    plans = sql(env, "SELECT COUNT(*) AS n FROM investmap_update_plan_runs")
    assert plans[0]["n"] == 2
