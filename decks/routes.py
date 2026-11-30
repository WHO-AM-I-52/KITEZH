# -*- coding: utf-8 -*-
"""Маршруты модуля подборок площадок (decks).

Библиотека площадок: список с фильтрами и карточка (только чтение).
Создание, правка, версии и деактивация добавляются следующими коммитами.
Просмотр доступен всем вошедшим; правка — право can_classifiers или роль admin/manager.
"""
from flask import (
    Blueprint, abort, flash, g, render_template, request, session,
)

from core.auth_utils import get_user_perm, login_required
from db import get_db
from decks import library
from decks.labels import SITE_TYPE_LABELS
from decks.library import LibraryError

decks_bp = Blueprint('decks', __name__, url_prefix='/decks',
                     template_folder='templates')

# (ключ, название, буква для компактного значка)
ENGINEERING_TITLES = (
    ('electricity', 'Электроснабжение', 'Э'),
    ('gas', 'Газоснабжение', 'Г'),
    ('water', 'Водоснабжение', 'В'),
    ('sewage', 'Водоотведение', 'К'),
)
FILTER_KEYS = (
    'q', 'district_id', 'site_type', 'area_min', 'area_max',
    'electricity', 'gas', 'water', 'sewage',
)


# ─── СОЕДИНЕНИЕ НА ВРЕМЯ ЗАПРОСА ────────────────────────────────────────────

def _db():
    conn = g.get('_decks_db')
    if conn is None:
        conn = get_db()
        g._decks_db = conn
    return conn


@decks_bp.teardown_request
def _close_db(exc):
    conn = g.pop('_decks_db', None)
    if conn is None:
        return
    try:
        if conn.in_transaction:
            conn.rollback()
    finally:
        conn.close()


# ─── ПРАВА ────────────────────────────────────────────────────────────────────────────────

def can_edit_library():
    """Правка библиотеки: can_classifiers (admin — всегда) или роль manager."""
    return bool(get_user_perm('can_classifiers')
                or session.get('role') in ('admin', 'manager'))


# ─── СПИСОК И КАРТОЧКА ──────────────────────────────────────────────────────────────

@decks_bp.route('/')
@login_required
def index():
    """Список площадок библиотеки с фильтрами."""
    filters = {k: request.args.get(k, '').strip() for k in FILTER_KEYS}
    conn = _db()
    try:
        sites = library.list_sites(conn, filters)
    except LibraryError as exc:
        flash(str(exc), 'danger')
        sites = []
    districts = conn.execute(
        'SELECT id, name FROM districts ORDER BY name').fetchall()
    return render_template(
        'decks/list.html',
        sites=sites, filters=filters, districts=districts,
        site_type_labels=SITE_TYPE_LABELS,
        status_labels=library.ENGINEERING_STATUS_LABELS,
        engineering=ENGINEERING_TITLES,
        can_edit=can_edit_library(),
    )


@decks_bp.route('/<int:site_id>')
@login_required
def detail(site_id):
    """Карточка площадки (текущая версия), только чтение."""
    site = library.get_site(_db(), site_id)
    if site is None:
        abort(404)
    return render_template(
        'decks/detail.html',
        site=site,
        version_label=library.version_label(site),
        site_type_labels=SITE_TYPE_LABELS,
        status_labels=library.ENGINEERING_STATUS_LABELS,
        engineering=ENGINEERING_TITLES,
        can_edit=can_edit_library(),
    )
