# -*- coding: utf-8 -*-
"""Маршруты модуля подборок площадок (decks).

Библиотека площадок: список с фильтрами, карточка, создание и правка.
Каждая правка создаёт новую версию площадки. История версий и деактивация —
следующим коммитом. Просмотр доступен всем вошедшим; правка — право
can_classifiers или роль admin/manager.
"""
from flask import (
    Blueprint, abort, flash, g, redirect, render_template, request, session,
    url_for,
)

from core.activity_log import log_action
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


def _require_edit():
    if not can_edit_library():
        abort(403)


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


# ─── СОЗДАНИЕ И ПРАВКА ────────────────────────────────────────────────────────

def _form_values():
    return {f: request.form.get(f, '') for f in library.VERSION_FIELDS}


def _render_form(values, site=None, is_new=True, status=200):
    districts = _db().execute(
        'SELECT id, name FROM districts ORDER BY name').fetchall()
    return render_template(
        'decks/form.html',
        values=values, site=site, is_new=is_new, districts=districts,
        comment=request.form.get('change_comment', ''),
        site_type_labels=SITE_TYPE_LABELS,
        status_labels=library.ENGINEERING_STATUS_LABELS,
        engineering=ENGINEERING_TITLES,
    ), status


@decks_bp.route('/new', methods=['GET', 'POST'])
@login_required
def new_site():
    """Новая площадка (версия 1)."""
    _require_edit()
    if request.method == 'POST':
        values = _form_values()
        conn = _db()
        try:
            site_id, _ = library.create_site(
                conn, values, session['user_id'],
                request.form.get('change_comment'))
            conn.commit()
        except LibraryError as exc:
            conn.rollback()
            flash(str(exc), 'danger')
            return _render_form(values, is_new=True, status=400)
        except Exception:
            conn.rollback()
            raise
        log_action(conn, session['user_id'], 'deck_site_create',
                   detail=f'Создана площадка #{site_id}')
        flash('Площадка создана', 'success')
        return redirect(url_for('decks.detail', site_id=site_id))
    return _render_form({}, is_new=True)


@decks_bp.route('/<int:site_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_site(site_id):
    """Правка площадки: создаёт новую версию, если данные изменились."""
    _require_edit()
    conn = _db()
    site = library.get_site(conn, site_id)
    if site is None:
        abort(404)
    if request.method == 'POST':
        values = _form_values()
        try:
            clean = library.clean_version_data(values)
            if all(clean[f] == site[f] for f in library.VERSION_FIELDS):
                flash('Данные не изменились: новая версия не создана', 'info')
                return redirect(url_for('decks.detail', site_id=site_id))
            library.add_version(
                conn, site_id, clean, session['user_id'],
                request.form.get('change_comment'))
            conn.commit()
        except LibraryError as exc:
            conn.rollback()
            flash(str(exc), 'danger')
            return _render_form(values, site=site, is_new=False, status=400)
        except Exception:
            conn.rollback()
            raise
        log_action(conn, session['user_id'], 'deck_site_edit',
                   detail=f'Изменена площадка #{site_id}: новая версия')
        flash('Изменения сохранены: создана новая версия', 'success')
        return redirect(url_for('decks.detail', site_id=site_id))
    values = {f: site[f] for f in library.VERSION_FIELDS}
    return _render_form(values, site=site, is_new=False)
