# ╔═══════════════════════════════════════════════════════════════╗
# ║ app.py                                                        ║
# ║ v3.0: quality_bp подключён                                   ║
# ║      fix #64 — ai_bp подключён                          ║
# ║      fix #61 — rate-limiting                                ║
# ║      fix #63 — _startup() вынесен из __main__           ║
# ║      feat: maintenance mode (.maintenance флаг)              ║
# ║      feat: errorhandler(500) → tray.notify_error()          ║
# ║      feat: admin_sql_bp — SQL-консоль админа               ║
# ║      fix #15 — админ проходит сквозь режим ТО              ║
# ║      fix #15 — /login и /change-password доступны в ТО     ║
# ║      feat #15 — update_bp: планировщик обновлений          ║
# ║      feat: kitezh_logger — централизованный логгер         ║
# ║      feat: portal_analysis_bp — анализ заполняемости       ║
# ║      fix: threaded=True — SSE-стрим обновления работает     ║
# ║      fix: _startup() чистит _pre_update.json при старте     ║
# ║      feat: letters_bp — журнал исходящих писем             ║
# ║      feat: tasks_bp — модуль «Задачи» (#9)                  ║
# ║      fix: waitress WSGI-сервер (без dev-warning)            ║
# ║      fix: access-лог в prod через @after_request            ║
# ╚═══════════════════════════════════════════════════════════════╝

import os
import sys
import logging
import traceback
import warnings
from datetime import timedelta, timezone, datetime, date

warnings.filterwarnings(
    'ignore',
    message='Workbook contains no default style',
    category=UserWarning,
    module='openpyxl',
)

# ─── Подавить werkzeug dev-warning и polling-спам ─────────────────────────────
# Фильтруем логи werkzeug до уровня ERROR (скрывает WARNING и access-лог).
# В development-режиме (APP_DEBUG=1) уровень сбрасывается ниже в блоке __main__.
_werkzeug_log = logging.getLogger('werkzeug')
_werkzeug_log.setLevel(logging.ERROR)

from flask import Flask, jsonify, render_template, request as flask_request, session

from db import BASE_DIR, run_migrations
from migrations import init_db, migrate_db, migrate_districts
from decks.schema import migrate_decks
from core.context_processors import inject_globals
from core.kitezh_logger import err_logger

app = Flask(__name__)

# ─── MAINTENANCE FLAG ──────────────────────────────────────────────────────────────────────────────────
_MAINTENANCE_FLAG = os.path.join(BASE_DIR, '.maintenance')
_PRE_UPDATE_FILE  = os.path.join(BASE_DIR, '_pre_update.json')
_UPDATING_LOCK    = os.path.join(BASE_DIR, '_updating.lock')

# ─── SECRET_KEY ──────────────────────────────────────────────────────────────────────────────────
from core.limiter import limiter
import secrets as _secrets
_KEY_FILE = os.path.join(BASE_DIR, '_secret.key')
_env_key  = os.environ.get('SECRET_KEY')
if _env_key:
    app.secret_key = _env_key
else:
    if os.path.exists(_KEY_FILE):
        app.secret_key = open(_KEY_FILE, 'r').read().strip()
    else:
        _new_key = _secrets.token_hex(32)
        try:
            with open(_KEY_FILE, 'w') as _f:
                _f.write(_new_key)
        except Exception:
            pass
        app.secret_key = _new_key

# ─── Настройки сессий ───────────────────────────────────────────────────────────────────────────
app.config['PERMANENT_SESSION_LIFETIME']   = timedelta(hours=8)
app.config['SESSION_REFRESH_EACH_REQUEST'] = True

# ─── LIMITER ────────────────────────────────────────────────────────────────────────────────────
limiter.init_app(app)

# ─── JINJA ФИЛЬТРЫ ───────────────────────────────────────────────────────────────────────────
@app.template_filter('todatetime')
def todatetime_filter(value):
    """Преобразует 'YYYY-MM-DD' в datetime.date.
    Используется в view.html для вычисления deadline_diff.
    При ошибке парсинга — возвращает текущую дату (deadline_diff = 0)."""
    if isinstance(value, date):
        return value
    if isinstance(value, datetime):
        return value.date()
    try:
        return datetime.strptime(str(value).strip()[:10], '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return date.today()

@app.template_filter('msk_datetime')
def msk_datetime_filter(value):
    """Преобразует ISO 8601 UTC в формат DD.MM.YYYY HH:MM MSK."""
    if value is None:
        return "—"

    try:
        if isinstance(value, datetime):
            parsed = value
        else:
            parsed = datetime.fromisoformat(str(value).strip())

        if parsed.tzinfo is None:
            return parsed.strftime("%d.%m.%Y %H:%M")

        msk_time = parsed.astimezone(
            timezone(timedelta(hours=3))
        )
        return f"{msk_time:%d.%m.%Y %H:%M} MSK"
    except (TypeError, ValueError):
        return str(value)
        
# ─── CONTEXT PROCESSOR ─────────────────────────────────────────────────────────────────────────────
app.context_processor(inject_globals)

# ─── MAINTENANCE MODE ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@app.route('/health')
def health():
    """Эндпойнт для проверки доступности сервера.
    Используется JS-пуллером на странице maintenance.html.
    Не требует авторизации, не блокируется лимитером."""
    return jsonify({'status': 'ok'})


@app.route('/maintenance-status')
def maintenance_status():
    """Возвращает текущее состояние режима ТО.
    503 — режим ТО активен, пользователи остаются на maintenance.html.
    200 — режим ТО снят, можно показывать уведомление и возвращать в систему."""
    if os.path.exists(_MAINTENANCE_FLAG):
        return jsonify({'status': 'maintenance'}), 503
    return jsonify({'status': 'ok'})


@app.before_request
def check_maintenance():
    """Если .maintenance существует — отдаём страницу ТО для всех запросов.
    Исключения:
      role == admin  — админ всегда проходит (управляет режимом ТО)
      /health        — JS-пуллер на странице ТО
      /maintenance-status — проверка снятия режима ТО
      /static/       — статика (CSS, JS, шрифты)
      /maintenance/  — роуты управления ТО (авторизация внутри)
      /ping          — хеартбит онлайн-присутствия
      /login         — точка входа (форма авторизации)
      /change-password — смена пароля при первом входе
    """
    if not os.path.exists(_MAINTENANCE_FLAG):
        return
    if session.get('role') == 'admin':
        return
    path = flask_request.path
    if (path == '/health'
            or path == '/maintenance-status'
            or path.startswith('/static/')
            or path.startswith('/maintenance/')
            or path == '/ping'
            or path == '/login'
            or path == '/change-password'):
        return
    return render_template('maintenance.html'), 503


# ─── BLUEPRINTS ────────────────────────────────────────────────────────────────────────────────────
from routes.phonebook_routes import phonebook_bp
from routes.search_routes    import search_bp
from routes.login_routes     import auth_bp
from requests_app            import requests_bp
from routes.admin_routes     import admin_bp
from routes.export_routes    import report_bp
from routes.info_routes      import misc_bp
from routes.update_routes    import update_bp
from routes.okved_admin      import okved_bp
from routes.okved_api        import okved_api_bp
from routes.egrul_api        import egrul_api_bp
from routes.settings_routes  import settings_bp
from routes.preview_routes   import preview_bp
from routes.phonebook_import import pb_import_bp
from routes.investmap_routes import investmap_bp
from api.requests_api        import api_bp
from routes.ai_routes        import ai_bp
from routes.quality_checks   import quality_bp
from routes.admin_sql_routes import admin_sql_bp
from portal_analysis.portal_analysis_routes import portal_analysis_bp
from letters import letters_bp
from tasks   import tasks_bp
from contracts import contracts_bp
from suggestions import suggestions_bp
from decks.routes import decks_bp
import services.backup_scheduler as backup_scheduler
import services.investmap_rf_sync_background as investmap_rf_sync_background

for bp in [
    phonebook_bp, search_bp,
    okved_bp, okved_api_bp, egrul_api_bp,
    auth_bp, requests_bp, admin_bp,
    report_bp, misc_bp, update_bp, settings_bp,
    preview_bp, pb_import_bp, investmap_bp,
    api_bp,
    ai_bp,
    quality_bp,
    admin_sql_bp,
    portal_analysis_bp,
    letters_bp,
    tasks_bp,
    contracts_bp,
    suggestions_bp,
    decks_bp,
]:
    app.register_blueprint(bp)


# ─── ОБРАБОТЧИК ОШИБОК ─────────────────────────────────────────────────────────────────────────────
@app.errorhandler(500)
def handle_500(exc):
    """
    Глобальный обработчик необработанных исключений Flask.
    Пишет traceback в logs/kitezh_errors.log.
    При Tray-режиме показывает Windows-уведомление.
    Уровень 'critical' — только 500 (по умолчанию).
    Уровень 'extended' — + полный traceback в сообщении.
    """
    _tb = traceback.format_exc()
    try:
        err_logger.error('HTTP 500  %s %s\n%s',
                         flask_request.method,
                         flask_request.path,
                         _tb)
    except Exception:
        pass
    try:
        from tray import notify_error, get_notify_level
        level = get_notify_level()
        if level == 'extended':
            msg = f"{flask_request.method} {flask_request.path}\n{_tb[-300:]}"
        else:
            msg = f"{flask_request.method} {flask_request.path} — {type(exc).__name__}"
        notify_error('⚠️ Ошибка KITEZH (500)', msg)
    except Exception:
        pass
    return render_template('500.html'), 500


# ─── ACCESS LOG (prod) ──────────────────────────────────────────────────────
# werkzeug в production подавлен до уровня ERROR, поэтому access-лог
# реализован через @after_request — работает и с waitress, и с dev-сервером.
# Фильтруем /ping, /health, /maintenance-status — хеартбит/polling
# не засоряют консоль. /static/ тоже пропускаем.
_ACCESS_SKIP = frozenset((
    '/ping',
    '/health',
    '/maintenance-status',
    '/api/online-users',
    '/api/update/pre-status',
    '/api/update/result',
    '/api/console/status',
))

@app.after_request
def _access_log(response):
    if flask_request.path in _ACCESS_SKIP:
        return response
    if flask_request.path.startswith('/static/'):
        return response
    ts = datetime.now().strftime('%H:%M:%S')
    print(
        f"[{ts}] {flask_request.method} {flask_request.path} → {response.status_code}",
        flush=True,
        file=sys.stdout,
    )
    return response


# ─── ИНИЦИАЛИЗАЦИЯ БД И ПЛАНИРОВЩИКА ─────────────────────────────────────────────────
def _startup():
    # Чистим .maintenance — снимаем режим ТО если остался после краша
    if os.path.exists(_MAINTENANCE_FLAG):
        try:
            os.remove(_MAINTENANCE_FLAG)
        except Exception:
            pass

    # Чистим _pre_update.json и _updating.lock — если остались после краша/
    # нештатного завершения, JS в changelog.html увидит phase=downloading/applying
    # и автоматически запустит SSE-стрим обновления без нажатия кнопки.
    for _stale in (_PRE_UPDATE_FILE, _UPDATING_LOCK):
        try:
            os.remove(_stale)
        except FileNotFoundError:
            pass
        except Exception:
            pass

    init_db()
    migrate_db()
    migrate_districts()
    run_migrations()
    migrate_decks()
    backup_scheduler.start()
    investmap_rf_sync_background.start()


_startup()


# ─── ТОЧКА ВХОДА ──────────────────────────────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    app_debug  = os.getenv('APP_DEBUG', '0')
    debug_flag = app_debug == '1'

    if debug_flag:
        # Режим разработки: Flask dev-server с reloader и полным логом
        _werkzeug_log.setLevel(logging.DEBUG)
        print(f"[DEV] Starting Flask dev-server debug=True, threaded=True")
        app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=True, threaded=True)
    else:
        # Production: waitress WSGI-сервер — нет dev-warning, нет access-лога werkzeug
        from waitress import serve
        # waitress пишет только WARNING+ по умолчанию — polling-спам не пройдёт
        logging.getLogger('waitress').setLevel(logging.WARNING)
        _host, _port = '0.0.0.0', 5000
        print(f"[PROD] KITEZH запущен на http://{_host}:{_port}  (waitress, threads=8)")
        serve(app, host=_host, port=_port, threads=8)
