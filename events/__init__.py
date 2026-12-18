# ╔══════════════════════════════════════════════════════════════╗
# ║ events/__init__.py                                           ║
# ║ Инвенты (праздничные оформления): реестр, флаги, админка.    ║
# ║ Флаг хранится в таблице settings: ключ event:<имя>, '1'/'0'. ║
# ║ Ресурсы инвента: static/events/<имя>/ (css + js).            ║
# ║ Подключение: after_app_request вставляет <link>/<script>     ║
# ║ перед </body> HTML-ответов, пока инвент включён в админке.   ║
# ║ Роуты навешиваются на admin_bp через register(admin_bp).     ║
# ╚══════════════════════════════════════════════════════════════╝

import time

from flask import abort, flash, redirect, render_template, request, url_for

from core.auth_utils import admin_required, login_required
from db import get_db

# Реестр инвентов. Новый инвент = новая запись + папка static/events/<имя>/.
EVENTS = {
    'new_year': {
        'title': 'Новый год',
        'description': (
            'Снег на странице входа, сугробы и ёлка в боковой панели, '
            'новогодние шары на заголовке K.I.T.E.Z.H.'
        ),
        'icon': 'bi-snow',
        'color': '#0d6efd',
        'css': 'events/new_year/new_year.css',
        'js': 'events/new_year/new_year.js',
        'asset_version': '1',
    },
}

_CACHE_TTL = 3.0
_cache = {}


def _setting_key(name):
    return f'event:{name}'


def is_enabled(name, conn=None):
    """True, если инвент включён. При любой ошибке чтения — False."""
    if name not in EVENTS:
        return False
    if conn is None:
        cached = _cache.get(name)
        if cached and time.monotonic() - cached[0] < _CACHE_TTL:
            return cached[1]
    own = conn is None
    try:
        if own:
            conn = get_db()
        row = conn.execute(
            'SELECT value FROM settings WHERE key=?', (_setting_key(name),)
        ).fetchone()
        value = bool(row) and str(row[0]) == '1'
    except Exception:
        return False
    finally:
        if own and conn is not None:
            conn.close()
    if own:
        _cache[name] = (time.monotonic(), value)
    return value


def set_enabled(conn, name, enabled):
    """Включить/выключить инвент. Выполняет commit."""
    if name not in EVENTS:
        raise KeyError(name)
    conn.execute(
        'INSERT INTO settings (key, value) VALUES (?, ?) '
        'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
        (_setting_key(name), '1' if enabled else '0'),
    )
    conn.commit()
    _cache.pop(name, None)


def _assets_html(names):
    parts = []
    for name in names:
        meta = EVENTS[name]
        ver = meta.get('asset_version', '1')
        css = url_for('static', filename=meta['css'])
        js = url_for('static', filename=meta['js'])
        parts.append(f'<link rel="stylesheet" href="{css}?v={ver}">')
        parts.append(f'<script src="{js}?v={ver}" defer></script>')
    return '\n'.join(parts)


def _inject_assets(response):
    """Вставляет ресурсы включённых инвентов перед </body>."""
    try:
        if response.status_code != 200:
            return response
        if response.direct_passthrough or response.is_streamed:
            return response
        if response.mimetype != 'text/html':
            return response
        if request.path.startswith('/static/'):
            return response
        enabled = [n for n in EVENTS if is_enabled(n)]
        if not enabled:
            return response
        body = response.get_data()
        idx = body.rfind(b'</body>')
        if idx < 0:
            return response
        snippet = ('\n' + _assets_html(enabled) + '\n').encode('utf-8')
        response.set_data(body[:idx] + snippet + body[idx:])
    except Exception:
        pass
    return response


def register(admin_bp):
    """Навесить страницу «Инвенты» и вставку ресурсов на общий admin_bp."""

    # ─── вставка ресурсов включённых инвентов во все HTML-страницы ───
    admin_bp.after_app_request(_inject_assets)

    # ─── /admin/events ───────────────────────────────────────────
    @admin_bp.route('/admin/events')
    @login_required
    @admin_required
    def admin_events():
        items = []
        conn = get_db()
        try:
            for key, meta in EVENTS.items():
                items.append({
                    'key': key,
                    'title': meta['title'],
                    'description': meta['description'],
                    'icon': meta['icon'],
                    'color': meta['color'],
                    'enabled': is_enabled(key, conn),
                })
        finally:
            conn.close()
        return render_template('admin/events.html', events=items)

    # ─── /admin/events/<name>/toggle ─────────────────────────────
    @admin_bp.route('/admin/events/<name>/toggle', methods=['POST'])
    @login_required
    @admin_required
    def admin_event_toggle(name):
        if name not in EVENTS:
            abort(404)
        enabled = request.form.get('enabled') == '1'
        conn = get_db()
        try:
            set_enabled(conn, name, enabled)
        finally:
            conn.close()
        flash(
            f'Инвент «{EVENTS[name]["title"]}» '
            f'{"включён" if enabled else "выключен"}.',
            'success',
        )
        return redirect(url_for('admin.admin_events'))
