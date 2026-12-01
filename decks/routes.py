# -*- coding: utf-8 -*-
"""Маршруты модуля подборок площадок (decks).

Библиотека площадок: список с фильтрами, карточка, создание, правка
(включая одно фото на версию), история версий с выбором текущей
версии (откат), деактивация и импорт из отслеживаемых карточек
Инвестиционной карты. Каждая правка создаёт новую версию
площадки. Просмотр доступен всем вошедшим; правка — право
can_classifiers или роль admin/manager.
"""
import os

from flask import (
    Blueprint, abort, current_app, flash, g, redirect, render_template,
    request, send_file, session, url_for,
)

from core.activity_log import log_action
from core.auth_utils import get_user_perm, login_required
from db import get_db
from decks import investmap_import, library, photos
from decks.labels import OBJECT_KIND_LABELS, SITE_TYPE_LABELS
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

# Ключ отчёта импорта -> подпись в сообщении (показываются только ненулевые).
IMPORT_REPORT_LINES = (
    ('created', 'создано площадок'),
    ('updated', 'обновлено (новая версия)'),
    ('unchanged', 'без изменений'),
    ('deactivated', 'деактивировано (карточка снята с мониторинга)'),
    ('inactive_in_library', 'выключены в библиотеке и не возвращены'),
    ('changed_in_api_manual',
     'изменились на карте, но площадку правили вручную'),
    ('no_snapshot', 'карточек без снимка'),
)
IMPORT_ERRORS_SHOWN = 5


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


# ─── ПРАВА ─────────────────────────────────────────────────────────────────────────────────────────

def can_edit_library():
    """Правка библиотеки: can_classifiers (admin — всегда) или роль manager."""
    return bool(get_user_perm('can_classifiers')
                or session.get('role') in ('admin', 'manager'))


def _require_edit():
    if not can_edit_library():
        abort(403)


# ─── СПИСОК И КАРТОЧКА ─────────────────────────────────────────────────────────────────────────

@decks_bp.route('/')
@login_required
def index():
    """Список площадок библиотеки с фильтрами."""
    filters = {k: request.args.get(k, '').strip() for k in FILTER_KEYS}
    can_edit = can_edit_library()
    show_inactive = can_edit and request.args.get('show_inactive') == '1'
    conn = _db()
    try:
        sites = library.list_sites(
            conn, filters, include_inactive=show_inactive)
    except LibraryError as exc:
        flash(str(exc), 'danger')
        sites = []
    districts = conn.execute(
        'SELECT id, name FROM districts ORDER BY name').fetchall()
    return render_template(
        'decks/list.html',
        sites=sites, filters=filters, districts=districts,
        site_type_labels=SITE_TYPE_LABELS,
        object_kind_labels=OBJECT_KIND_LABELS,
        status_labels=library.ENGINEERING_STATUS_LABELS,
        engineering=ENGINEERING_TITLES,
        can_edit=can_edit, show_inactive=show_inactive,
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
        object_kind_labels=OBJECT_KIND_LABELS,
        status_labels=library.ENGINEERING_STATUS_LABELS,
        engineering=ENGINEERING_TITLES,
        can_edit=can_edit_library(),
    )


@decks_bp.route('/photo/<name>')
@login_required
def photo(name):
    """Фото площадки (для всех вошедших). Допускаются только имена
    вида <32 hex>.jpg|png — выход за пределы каталога невозможен."""
    path = photos.photo_abs_path(name)
    if path is None or not os.path.isfile(path):
        abort(404)
    mimetype = 'image/png' if name.endswith('.png') else 'image/jpeg'
    return send_file(path, mimetype=mimetype, max_age=86400)


# ─── СОЗДАНИЕ И ПРАВКА ───────────────────────────────────────────────────────────────

def _form_values():
    return {f: request.form.get(f, '') for f in library.VERSION_FIELDS}


def _apply_photo(values, current_photo):
    """Фото из формы: новый файл заменяет текущее, флажок
    «Удалить фото» убирает его из новой версии (файл остаётся для старых
    версий). Имя файла из поля формы не доверяется: берётся текущее
    из БД. Возвращает текст ошибки или None."""
    values['photo_path'] = current_photo or ''
    upload = request.files.get('photo')
    if upload and upload.filename:
        stored, error = photos.save_photo(upload)
        if error:
            return error
        values['photo_path'] = stored
    elif request.form.get('remove_photo') == '1':
        values['photo_path'] = ''
    return None


def _render_form(values, site=None, is_new=True, status=200):
    districts = _db().execute(
        'SELECT id, name FROM districts ORDER BY name').fetchall()
    return render_template(
        'decks/form.html',
        values=values, site=site, is_new=is_new, districts=districts,
        comment=request.form.get('change_comment', ''),
        site_type_labels=SITE_TYPE_LABELS,
        object_kind_labels=OBJECT_KIND_LABELS,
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
        photo_error = _apply_photo(values, '')
        if photo_error:
            flash(photo_error, 'danger')
            return _render_form(values, is_new=True, status=400)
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
        photo_error = _apply_photo(values, site['photo_path'])
        if photo_error:
            flash(photo_error, 'danger')
            return _render_form(values, site=site, is_new=False, status=400)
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


# ─── ИСТОРИЯ ВЕРСИЙ И ДЕАКТИВАЦИЯ ────────────────────────────────────────────────────────

@decks_bp.route('/<int:site_id>/history')
@login_required
def history(site_id):
    """История версий площадки (просмотр для всех, выбор версии — редакторам)."""
    conn = _db()
    site = library.get_site(conn, site_id)
    if site is None:
        abort(404)
    versions = library.list_versions(conn, site_id)
    return render_template(
        'decks/history.html',
        site=site, versions=versions,
        labels={v['id']: library.version_label(v) for v in versions},
        can_edit=can_edit_library(),
    )


@decks_bp.route('/<int:site_id>/versions/<int:version_id>/current',
                methods=['POST'])
@login_required
def set_current(site_id, version_id):
    """Сделать версию текущей (откат на прежнюю). Версии не удаляются."""
    _require_edit()
    conn = _db()
    if library.get_site(conn, site_id) is None:
        abort(404)
    try:
        library.set_current_version(conn, site_id, version_id)
        conn.commit()
    except LibraryError as exc:
        conn.rollback()
        flash(str(exc), 'danger')
        return redirect(url_for('decks.history', site_id=site_id))
    except Exception:
        conn.rollback()
        raise
    version = library.get_version(conn, version_id)
    log_action(conn, session['user_id'], 'deck_site_version',
               detail=(f'Площадка #{site_id}: текущая версия '
                       f"{version['version_no']}"))
    flash(f"Текущая версия: {version['version_no']}", 'success')
    return redirect(url_for('decks.history', site_id=site_id))


@decks_bp.route('/<int:site_id>/active', methods=['POST'])
@login_required
def toggle_active(site_id):
    """Деактивация площадки или возврат в библиотеку (удаления нет)."""
    _require_edit()
    conn = _db()
    site = library.get_site(conn, site_id)
    if site is None:
        abort(404)
    make_active = not bool(site['is_active'])
    try:
        library.set_active(conn, site_id, make_active)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    log_action(conn, session['user_id'], 'deck_site_active',
               detail=(f'Площадка #{site_id}: '
                       f"{'возвращена в библиотеку' if make_active else 'деактивирована'}"))
    flash('Площадка возвращена в библиотеку' if make_active
          else 'Площадка деактивирована и не будет предлагаться при выборе', 'success')
    return redirect(url_for('decks.detail', site_id=site_id))


# ─── ИМПОРТ ИЗ ИНВЕСТКАРТЫ ──────────────────────────────────────────────────

def _import_summary(report):
    """Короткая сводка отчёта импорта: только ненулевые показатели."""
    parts = ['%s: %d' % (label, report[key])
             for key, label in IMPORT_REPORT_LINES if report[key]]
    return '; '.join(parts) if parts else 'отслеживаемых карточек для импорта нет'


@decks_bp.route('/import-investmap', methods=['POST'])
@login_required
def import_investmap():
    """Импорт площадок из отслеживаемых карточек Инвесткарты.

    Запросов к API нет: берутся сохранённые снимки. Импорт — одна
    транзакция: при сбое не сохраняется ничего.
    """
    _require_edit()
    conn = _db()
    try:
        report = investmap_import.sync_from_investmap(
            conn, session['user_id'])
        conn.commit()
    except Exception as exc:
        conn.rollback()
        current_app.logger.exception('Импорт из Инвесткарты не выполнен')
        flash(f'Импорт из Инвесткарты не выполнен, изменений нет: {exc}', 'danger')
        return redirect(url_for('decks.index'))
    summary = _import_summary(report)
    log_action(conn, session['user_id'], 'deck_investmap_import',
               detail=f'Импорт из Инвесткарты: {summary}')
    errors = report['errors']
    flash('Импорт из Инвесткарты завершён. ' + summary,
          'warning' if errors else 'success')
    for global_id, text in errors[:IMPORT_ERRORS_SHOWN]:
        flash(f'Карточка {global_id} не импортирована: {text}', 'warning')
    if len(errors) > IMPORT_ERRORS_SHOWN:
        flash(f'Ещё ошибок по карточкам: {len(errors) - IMPORT_ERRORS_SHOWN}', 'warning')
    return redirect(url_for('decks.index'))


# Страница подборки обращения: маршруты /decks/request/<id> регистрируются
# на decks_bp при импорте decks/deck_routes.py. Импорт в конце файла намеренно:
# модуль берёт decks_bp, _db и константы отсюда.
from decks import deck_routes  # noqa: E402,F401
