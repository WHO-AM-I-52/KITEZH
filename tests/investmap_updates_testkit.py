# -*- coding: utf-8 -*-
"""Общие средства тестов маршрутов актуализации данных Инвесткарты (D2).

Не содержит тестов. Даёт изолированное Flask-приложение (только
investmap_bp и заглушка auth), временную SQLite-БД через реальные
миграции, временную папку загрузок и вспомогательные функции.
Файлы test_investmap_updates_routes_*.py импортируют отсюда фикстуру env.
"""
import io
import os
import re
import sqlite3
import sys
from types import SimpleNamespace

import jinja2
import pytest
from flask import Blueprint, Flask

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import migrations as migrations_module  # noqa: E402
import routes.investmap_updates_routes as updates_routes  # noqa: E402
from routes.investmap_bp import investmap_bp  # noqa: E402
from services.investmap_data_updates_migrations import (  # noqa: E402
    migrate_investmap_data_updates,
)

auth_bp = Blueprint("auth", __name__)


def login_stub():
    return "login", 401


# endpoint «auth.login» нужен login_required (url_for('auth.login'));
# имя «login» в модуле занято помощником login(env, ...).
auth_bp.add_url_rule("/login", endpoint="login", view_func=login_stub)


def make_app():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    app = Flask(__name__, template_folder=os.path.join(root, "templates"))
    app.config.update(TESTING=True, SECRET_KEY="test")
    app.register_blueprint(auth_bp)
    app.register_blueprint(investmap_bp)
    stub_dir = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "_stub_templates"
    )
    app.create_jinja_environment()
    app.jinja_loader = jinja2.ChoiceLoader(
        [jinja2.FileSystemLoader(stub_dir), app.jinja_loader]
    )
    return app


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.db")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(migrations_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "_migrated", False)
    monkeypatch.setattr(
        updates_routes, "INVESTMAP_UPDATES_UPLOAD_DIR", str(uploads)
    )
    migrations_module.init_db()
    migrations_module.migrate_db()
    migrations_module.migrate_districts()
    db_module.run_migrations()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    migrate_investmap_data_updates(conn)
    conn.execute(
        "INSERT INTO users (username, password, full_name, role)"
        " VALUES ('tester', 'x', 'Тестер', 'employee')"
    )
    user_id = conn.execute(
        "SELECT id FROM users WHERE username='tester'"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO investmap_update_plan_runs (period_start, period_end)"
        " VALUES ('2026-01-01', '2026-03-31')"
    )
    plan_id = conn.execute(
        "SELECT id FROM investmap_update_plan_runs"
    ).fetchone()[0]
    cat = conn.execute(
        "SELECT id FROM investmap_update_categories"
        " WHERE code='investment_sites'"
    ).fetchone()[0]
    other_cat = conn.execute(
        "SELECT id FROM investmap_update_categories"
        " WHERE code='regional_analytics'"
    ).fetchone()[0]
    districts = conn.execute(
        "SELECT id, name FROM districts ORDER BY id LIMIT 3"
    ).fetchall()
    assert len(districts) == 3, "в тестовой БД нет районов"
    rec_ids = []
    for d in districts:
        rec_ids.append(conn.execute(
            "INSERT INTO investmap_update_records (plan_run_id, category_id,"
            " source_type, district_id, source_name_snapshot)"
            " VALUES (?, ?, 'district', ?, ?)",
            (plan_id, cat, d["id"], d["name"]),
        ).lastrowid)
    org = conn.execute(
        "SELECT id, name FROM investmap_update_organizations"
        " ORDER BY id LIMIT 1"
    ).fetchone()
    other_rec = conn.execute(
        "INSERT INTO investmap_update_records (plan_run_id, category_id,"
        " source_type, organization_id, source_name_snapshot)"
        " VALUES (?, ?, 'organization', ?, ?)",
        (plan_id, other_cat, org["id"], org["name"]),
    ).lastrowid
    conn.commit()
    conn.close()

    return SimpleNamespace(
        client=make_app().test_client(), db_path=db_path, uploads=uploads,
        user_id=user_id, plan_id=plan_id, cat=cat, recs=rec_ids,
        other_rec=other_rec, list_url="/investmap/updates",
        plan_url=f"/investmap/updates/{plan_id}",
        export_url=f"/investmap/updates/plans/{plan_id}/export",
        cat_url=f"/investmap/updates/plans/{plan_id}/categories/{cat}/request",
    )


def login(env, view=True, manage=True, role="employee"):
    with env.client.session_transaction() as s:
        s["user_id"] = env.user_id
        s["role"] = role
        s["perm_can_view_investmap_updates"] = int(view)
        s["perm_can_manage_investmap_updates"] = int(manage)


def sql(env, query, params=()):
    conn = sqlite3.connect(env.db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(query, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def rec(env, rid):
    return sql(
        env, "SELECT * FROM investmap_update_records WHERE id=?", (rid,)
    )[0]


def docs(env):
    return sql(env, "SELECT * FROM investmap_update_documents ORDER BY id")


def record_url(rid):
    return f"/investmap/updates/records/{rid}"


def save(env, rid, **fields):
    """POST сохранения строки; fields перекрывают значения по умолчанию."""
    data = {
        "plan_id": str(env.plan_id), "status": "planned",
        "changes_count": "0", "category": str(env.cat),
    }
    data.update(fields)
    return env.client.post(
        record_url(rid), data=data, content_type="multipart/form-data"
    )


def upload_file(content=b"DATA", name="request.docx"):
    return (io.BytesIO(content), name)


def html_of(response):
    return response.get_data(as_text=True)


def follow(env, response):
    """GET по Location редиректа без якоря; возвращает HTML."""
    return html_of(env.client.get(response.headers["Location"].split("#")[0]))


def active_tab(html):
    m = re.search(
        r'class="nav-link active"\s+data-update-category-filter="([^"]+)"',
        html,
    )
    return m.group(1) if m else None
