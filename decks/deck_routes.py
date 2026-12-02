# -*- coding: utf-8 -*-
# decks/deck_routes.py — страница подборки площадок обращения.
#
# Маршруты регистрируются на decks_bp (импорт в конце decks/routes.py).
# Просмотр и скачивание презентации — всем вошедшим; правка — по
# decks.deck_access.

import io

from flask import (
    abort, flash, redirect, render_template, request, send_file, session,
    url_for,
)

from core.activity_log import log_action
from core.auth_utils import get_user_perm, login_required
from decks import deck_service as ds
from decks import library, photos
from decks.deck_access import REQUEST_STATUS_LABELS, deck_access
from decks.deck_service import DeckError
from decks.export_name import export_filename
from decks.labels import OBJECT_KIND_LABELS, SITE_TYPE_LABELS
from decks.routes import ENGINEERING_TITLES, FILTER_KEYS, _db, decks_bp

CANDIDATES_SHOWN = 50
TITLE_FIELDS_MAX = 500
PPTX_MIMETYPE = (
    'application/vnd.openxmlformats-officedocument.presentationml.presentation')


def _access(conn, rid):
    access = deck_access(
        conn, rid, session['user_id'], session.get('role'),
        bool(get_user_perm('can_edit_others')))
    if access is None:
        abort(404)
    return access


def _require_edit(conn, rid):
    access = _access(conn, rid)
    if not access['can_edit']:
        abort(403)
    return access


def _deck_and_slide(conn, rid, slide_id):
    deck = ds.get_deck(conn, rid)
    if deck is None:
        abort(404)
    slide = conn.execute(
        "SELECT * FROM deck_slides WHERE id=? AND deck_id=?",
        (slide_id, deck['id'])).fetchone()
    if slide is None:
        abort(404)
    return deck, slide


def _back(rid):
    return redirect(url_for('decks.request_deck', rid=rid))


def _commit_or_flash(conn, rid, action, success=None):
    """Выполняет action(); коммит при успехе, откат и сообщение при ошибке."""
    try:
        action()
        conn.commit()
    except DeckError as exc:
        conn.rollback()
        flash(str(exc), 'danger')
        return False
    except Exception:
        conn.rollback()
        raise
    if success:
        flash(success, 'success')
    return True


@decks_bp.route('/request/<int:rid>')
@login_required
def request_deck(rid):
    """Подборка обращения: титул, слайды, добавление площадок."""
    conn = _db()
    access = _access(conn, rid)
    deck = ds.get_deck(conn, rid)
    if deck is None and access['can_edit']:
        deck = ds.ensure_deck(conn, rid, session['user_id'])
        conn.commit()
    slides = ds.list_slides(conn, deck['id']) if deck else []

    query = request.args.get('q', '').strip()
    candidates = []
    if deck is not None and access['can_edit']:
        filters = {k: '' for k in FILTER_KEYS}
        filters['q'] = query
        try:
            sites = library.list_sites(conn, filters)
        except library.LibraryError as exc:
            flash(str(exc), 'danger')
            sites = []
        taken = {s['site_id'] for s in slides}
        candidates = [s for s in sites if s['site_id'] not in taken]
    total_candidates = len(candidates)

    req = conn.execute(
        "SELECT id, request_number, project_name, applicant_short_name, "
        "status FROM requests WHERE id=?", (rid,)).fetchone()
    return render_template(
        'decks/deck.html',
        rid=rid, req=req, deck=deck, slides=slides, access=access,
        status_label=REQUEST_STATUS_LABELS.get(access['status'],
                                               access['status']),
        query=query, candidates=candidates[:CANDIDATES_SHOWN],
        total_candidates=total_candidates, shown=CANDIDATES_SHOWN,
        settings=ds.get_settings(conn),
        object_kind_labels=OBJECT_KIND_LABELS,
        site_type_labels=SITE_TYPE_LABELS,
    )


@decks_bp.route('/request/<int:rid>/export.pptx')
@login_required
def deck_export(rid):
    """Скачивание презентации подборки (всем, кто видит подборку)."""
    conn = _db()
    _access(conn, rid)
    deck = ds.get_deck(conn, rid)
    slides = ds.list_slides(conn, deck['id']) if deck else []
    if not slides:
        flash('В подборке нет площадок: презентацию собирать не из чего', 'warning')
        return _back(rid)
    req = conn.execute(
        "SELECT id, request_number FROM requests WHERE id=?",
        (rid,)).fetchone()
    try:
        from decks import pptx_export
    except ImportError:
        flash('Не установлена библиотека python-pptx: экспорт недоступен', 'danger')
        return _back(rid)
    try:
        data = pptx_export.build_presentation(
            deck, slides, ds.get_settings(conn),
            photo_resolver=photos.photo_abs_path)
    except pptx_export.PptxExportError as exc:
        flash(str(exc), 'danger')
        return _back(rid)
    log_action(conn, session['user_id'], 'deck_export', rid,
               'Скачана презентация подборки (площадок: %d)' % len(slides))
    return send_file(
        io.BytesIO(data), mimetype=PPTX_MIMETYPE, as_attachment=True,
        download_name=export_filename(req['request_number'], rid))


@decks_bp.route('/request/<int:rid>/title', methods=['POST'])
@login_required
def deck_title(rid):
    conn = _db()
    _require_edit(conn, rid)
    deck = ds.get_deck(conn, rid)
    if deck is None:
        abort(404)
    text = request.form.get('title_text', '')[:TITLE_FIELDS_MAX]
    year = request.form.get('title_date', '')[:20]
    if _commit_or_flash(
            conn, rid, lambda: ds.update_title(conn, deck['id'], text, year),
            'Титульный слайд сохранён'):
        log_action(conn, session['user_id'], 'deck_title', rid,
                   'Изменён титульный слайд подборки')
    return _back(rid)


@decks_bp.route('/request/<int:rid>/add', methods=['POST'])
@login_required
def deck_add(rid):
    conn = _db()
    _require_edit(conn, rid)
    deck = ds.get_deck(conn, rid)
    if deck is None:
        abort(404)
    try:
        site_id = int(request.form.get('site_id', ''))
    except ValueError:
        flash('Не выбрана площадка', 'danger')
        return _back(rid)
    if _commit_or_flash(
            conn, rid,
            lambda: ds.add_site(conn, deck['id'], site_id, session['user_id']),
            'Площадка добавлена в подборку'):
        log_action(conn, session['user_id'], 'deck_slide_add', rid,
                   'В подборку добавлена площадка #%d' % site_id)
    return _back(rid)


@decks_bp.route('/request/<int:rid>/slide/<int:slide_id>/move',
                methods=['POST'])
@login_required
def deck_slide_move(rid, slide_id):
    conn = _db()
    _require_edit(conn, rid)
    _deck_and_slide(conn, rid, slide_id)
    delta = -1 if request.form.get('direction') == 'up' else 1
    _commit_or_flash(conn, rid, lambda: ds.move_slide(conn, slide_id, delta))
    return _back(rid)


@decks_bp.route('/request/<int:rid>/slide/<int:slide_id>/remove',
                methods=['POST'])
@login_required
def deck_slide_remove(rid, slide_id):
    conn = _db()
    _require_edit(conn, rid)
    _, slide = _deck_and_slide(conn, rid, slide_id)
    site_id = slide['site_id']
    if _commit_or_flash(conn, rid, lambda: ds.remove_slide(conn, slide_id),
                        'Слайд удалён из подборки'):
        log_action(conn, session['user_id'], 'deck_slide_remove', rid,
                   'Из подборки удалена площадка #%d' % site_id)
    return _back(rid)


@decks_bp.route('/request/<int:rid>/slide/<int:slide_id>/refresh',
                methods=['POST'])
@login_required
def deck_slide_refresh(rid, slide_id):
    conn = _db()
    _require_edit(conn, rid)
    _deck_and_slide(conn, rid, slide_id)
    result = {}
    if _commit_or_flash(
            conn, rid,
            lambda: result.update(
                changed=ds.refresh_slide_version(conn, slide_id))):
        flash('Слайд переведён на текущую версию площадки'
              if result.get('changed') else 'Версия уже актуальна',
              'success' if result.get('changed') else 'info')
    return _back(rid)


@decks_bp.route('/request/<int:rid>/slide/<int:slide_id>/reset',
                methods=['POST'])
@login_required
def deck_slide_reset(rid, slide_id):
    conn = _db()
    _require_edit(conn, rid)
    _deck_and_slide(conn, rid, slide_id)
    _commit_or_flash(conn, rid, lambda: ds.reset_slide(conn, slide_id),
                     'Правки полей сняты, слайд соответствует библиотеке')
    return redirect(url_for('decks.deck_slide_edit', rid=rid,
                            slide_id=slide_id))


@decks_bp.route('/request/<int:rid>/slide/<int:slide_id>',
                methods=['GET', 'POST'])
@login_required
def deck_slide_edit(rid, slide_id):
    """Правка слайда в подборке (библиотека не меняется)."""
    conn = _db()
    access = _access(conn, rid)
    deck, slide = _deck_and_slide(conn, rid, slide_id)

    if request.method == 'POST':
        if not access['can_edit']:
            abort(403)
        changes = {f: request.form.get(f, '') for f in ds.SLIDE_FIELDS}
        extra = {k: request.form.get(k, '') for k in ds.EXTRA_FIELDS}
        note = request.form.get('service_note', '')
        if _commit_or_flash(
                conn, rid,
                lambda: ds.update_slide(conn, slide_id, changes, extra, note),
                'Слайд сохранён'):
            log_action(conn, session['user_id'], 'deck_slide_edit', rid,
                       'Правка слайда подборки (площадка #%d)'
                       % slide['site_id'])
            return _back(rid)
        values = dict(changes, **extra, service_note=note)
        view = [s for s in ds.list_slides(conn, deck['id'])
                if s['id'] == slide_id][0]
        return _render_slide_form(rid, view, values, access), 400

    view = [s for s in ds.list_slides(conn, deck['id'])
            if s['id'] == slide_id][0]
    values = dict(view['data'], service_note=view['service_note'])
    return _render_slide_form(rid, view, values, access)


def _render_slide_form(rid, view, values, access):
    return render_template(
        'decks/slide_edit.html',
        rid=rid, slide=view, values=values, access=access,
        object_kind_labels=OBJECT_KIND_LABELS,
        site_type_labels=SITE_TYPE_LABELS,
        status_labels=library.ENGINEERING_STATUS_LABELS,
        engineering=ENGINEERING_TITLES,
    )
