# -*- coding: utf-8 -*-
# routes/investmap_updates_routes.py — маршруты квартальной актуализации
# данных Инвесткарты (/investmap/updates...).
# Перенесено из routes/investmap_routes.py (этап A2).
# Этап B1: сохранение строки принимает необязательный документ
# и возвращает пользователя к изменённой строке (якорь + категория).
# Этап E1.2: автоматический статус «Площадки обновлены» (sites_updated)
# по числу изменений — правило в services.investmap_data_updates_service.
# Этап E2.2: общий запрос по категории плана (один номер и один
# файл на все строки категории) — services.investmap_data_updates_bulk.
# R1/R2: записывающие маршруты перехватывают sqlite3.Error (в том числе
# «database is locked» при commit) и RuntimeError: откат БД и удаление файлов.
# R5: активная категория и порядок статусов для сортировки
# считаются здесь и передаются в шаблон, а не вычисляются в Jinja.

import os
import shutil
import sqlite3
import uuid

from flask import (
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

from core.auth_utils import (
    get_user_perm,
    login_required,
)
from db import get_db, UPLOADS_DIR
from routes.investmap_bp import investmap_bp
from services.investmap_data_updates_bulk import (
    apply_category_request,
)
from services.investmap_data_updates_export import (
    build_update_plan_export_xlsx,
)
from services.investmap_data_updates_service import (
    RECORD_STATUS_LABELS,
    create_or_get_update_plan,
    get_update_plan_by_id,
    list_update_plans,
    list_update_records,
    resolve_record_status,
    update_record_details,
    update_record_status,
    add_record_document,
    list_record_documents,
)

INVESTMAP_UPDATES_UPLOAD_DIR = os.path.join(
    UPLOADS_DIR,
    "investmap_updates",
)
os.makedirs(INVESTMAP_UPDATES_UPLOAD_DIR, exist_ok=True)

# Порядок статусов по workflow для сортировки таблицы плана.
RECORD_STATUS_SORT_ORDER = {
    "planned": 0,
    "request_sent": 1,
    "overdue": 2,
    "response_received": 3,
    "sites_updated": 4,
}


def _can_view_investmap_updates() -> bool:
    """Проверяет доступ к просмотру актуализации Инвесткарты."""
    return (
        session.get("role") == "admin"
        or get_user_perm("can_view_investmap_updates")
        or get_user_perm("can_manage_investmap_updates")
    )


def _can_manage_investmap_updates() -> bool:
    """Проверяет доступ к управлению актуализацией Инвесткарты."""
    return (
        session.get("role") == "admin"
        or get_user_perm("can_manage_investmap_updates")
    )


def _clean_category_arg(value: str | None) -> str | None:
    """Допускает только 'all' или числовой ID категории из формы."""
    value = (value or "").strip()
    if value == "all" or value.isdigit():
        return value
    return None


def _resolve_active_category(records, requested: str | None) -> str:
    """Возвращает ID активной категории или 'all', если категории нет в плане."""
    known_ids = {str(record["category_id"]) for record in records}
    requested = (requested or "").strip()
    return requested if requested in known_ids else "all"


def _plan_redirect(
    plan_id: int,
    record_id: int | None = None,
    category: str | None = None,
):
    """Редирект на план; якорь возвращает к изменённой строке."""
    return redirect(
        url_for(
            "investmap.investmap_updates_plan",
            plan_id=plan_id,
            category=category,
            _anchor=f"record-{record_id}" if record_id is not None else None,
        )
    )


@investmap_bp.route("/investmap/updates")
@login_required
def investmap_updates():
    """Список квартальных планов актуализации Инвесткарты."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    return render_template(
        "investmap_data_updates.html",
        plans=list_update_plans(db),
        can_manage_updates=_can_manage_investmap_updates(),
        is_admin=session.get("role") == "admin",
    )


@investmap_bp.route("/investmap/updates/<int:plan_id>")
@login_required
def investmap_updates_plan(plan_id: int):
    """Детали квартального плана актуализации."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    plan = get_update_plan_by_id(db, plan_id)
    if plan is None:
        abort(404)

    records = list_update_records(db, plan_id)
    documents_by_record = {
        record["id"]: list_record_documents(db, record["id"])
        for record in records
    }

    return render_template(
        "investmap_data_update_plan.html",
        plan=plan,
        records=records,
        documents_by_record=documents_by_record,
        active_category=_resolve_active_category(
            records,
            request.args.get("category"),
        ),
        status_order=RECORD_STATUS_SORT_ORDER,
        can_manage_updates=_can_manage_investmap_updates(),
        is_admin=session.get("role") == "admin",
    )


@investmap_bp.route(
    "/investmap/updates/plans/<int:plan_id>/export"
)
@login_required
def investmap_updates_export_plan(plan_id: int):
    """Выгружает итоговый XLSX-файл квартального плана актуализации."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    plan = get_update_plan_by_id(db, plan_id)
    if plan is None:
        abort(404)

    records = list_update_records(db, plan_id)
    output = build_update_plan_export_xlsx(plan, records)

    period_start = str(plan["period_start"]).replace("-", ".")
    period_end = str(plan["period_end"]).replace("-", ".")
    filename = (
        f"Итоги_актуализации_Инвесткарты_"
        f"{period_start}-{period_end}.xlsx"
    )

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )


@investmap_bp.route(
    "/investmap/updates/records/<int:record_id>",
    methods=["POST"],
)
@login_required
def investmap_updates_update_record(record_id: int):
    """
    Сохраняет статус, рабочие данные строки и (необязательно) документ.

    Если в форме выбран файл, поля строки и документ сохраняются
    одной транзакцией: при ошибке откатываются и поля, и запись
    о документе, а уже сохранённый файл удаляется.

    Итоговый статус определяет resolve_record_status: при
    changes_count > 0 это sites_updated, при нуле неизменённый
    sites_updated возвращается в response_received.
    """
    if not _can_manage_investmap_updates():
        abort(403)

    plan_id_raw = (request.form.get("plan_id") or "").strip()
    try:
        plan_id = int(plan_id_raw)
    except ValueError:
        abort(400)

    status = (request.form.get("status") or "").strip()
    request_letter_number = request.form.get("request_letter_number")
    response_letter_number = request.form.get("response_letter_number")
    note = request.form.get("note")
    changes_count_raw = (request.form.get("changes_count") or "").strip()
    document_type = (request.form.get("document_type") or "").strip()
    uploaded_file = request.files.get("document")
    category = _clean_category_arg(request.form.get("category"))
    user_id = session.get("user_id")

    has_file = uploaded_file is not None and bool(uploaded_file.filename)
    original_name = ""
    safe_name = ""

    if has_file:
        original_name = uploaded_file.filename
        safe_name = secure_filename(original_name)
        if not safe_name:
            flash("Недопустимое имя файла.", "danger")
            return _plan_redirect(plan_id, record_id, category)

    db = get_db()
    file_path = None
    final_status = status

    try:
        changes_count = int(changes_count_raw or "0")
        if changes_count < 0:
            raise ValueError

        update_record_details(
            db,
            record_id=record_id,
            updated_by_user_id=user_id,
            request_letter_number=request_letter_number,
            response_letter_number=response_letter_number,
            changes_count=changes_count,
            note=note,
        )
        final_status = resolve_record_status(
            db,
            record_id=record_id,
            requested_status=status,
            changes_count=changes_count,
        )
        update_record_status(
            db,
            record_id=record_id,
            status=final_status,
            updated_by_user_id=user_id,
        )

        if has_file:
            stored_name = f"{uuid.uuid4().hex}_{safe_name}"
            file_path = os.path.join(
                INVESTMAP_UPDATES_UPLOAD_DIR,
                stored_name,
            )
            uploaded_file.save(file_path)
            add_record_document(
                db,
                record_id=record_id,
                document_type=document_type,
                original_name=original_name,
                stored_name=stored_name,
                uploaded_by_user_id=user_id,
            )

        db.commit()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        db.rollback()
        if file_path and os.path.exists(file_path):
            os.remove(file_path)
        flash(str(error) or "Проверьте данные строки.", "danger")
    else:
        if has_file:
            flash(
                "Строка актуализации сохранена, документ загружен.",
                "success",
            )
        else:
            flash("Строка актуализации сохранена.", "success")

        if final_status != status:
            flash(
                "Статус автоматически изменён на «"
                f"{RECORD_STATUS_LABELS.get(final_status, final_status)}».",
                "info",
            )
    finally:
        db.close()

    return _plan_redirect(plan_id, record_id, category)


@investmap_bp.route(
    "/investmap/updates/plans/<int:plan_id>/categories/<int:category_id>/request",
    methods=["POST"],
)
@login_required
def investmap_updates_category_request(plan_id: int, category_id: int):
    """
    Общий запрос по категории плана: один исходящий номер
    и (необязательно) один файл для всех строк категории.

    Файл сохраняется один раз и копируется на каждую строку под
    уникальным именем (stored_name в БД уникален). Все действия
    выполняются одной транзакцией: при ошибке БД откатывается,
    а все созданные файлы-копии удаляются.
    """
    if not _can_manage_investmap_updates():
        abort(403)

    request_letter_number = request.form.get("request_letter_number")
    uploaded_file = request.files.get("document")
    category = _clean_category_arg(request.form.get("category"))
    if category is None:
        category = str(category_id)
    user_id = session.get("user_id")

    has_file = uploaded_file is not None and bool(uploaded_file.filename)
    original_name = ""
    safe_name = ""

    if has_file:
        original_name = uploaded_file.filename
        safe_name = secure_filename(original_name)
        if not safe_name:
            flash("Недопустимое имя файла.", "danger")
            return _plan_redirect(plan_id, None, category)

    db = get_db()
    created_paths = []

    try:
        if get_update_plan_by_id(db, plan_id) is None:
            raise ValueError("План актуализации не найден.")

        result = apply_category_request(
            db,
            plan_run_id=plan_id,
            category_id=category_id,
            request_letter_number=request_letter_number,
            updated_by_user_id=user_id,
        )

        if has_file:
            first_path = None
            for target_record_id in result["record_ids"]:
                stored_name = f"{uuid.uuid4().hex}_{safe_name}"
                file_path = os.path.join(
                    INVESTMAP_UPDATES_UPLOAD_DIR,
                    stored_name,
                )
                created_paths.append(file_path)

                if first_path is None:
                    uploaded_file.save(file_path)
                    first_path = file_path
                else:
                    shutil.copyfile(first_path, file_path)

                add_record_document(
                    db,
                    record_id=target_record_id,
                    document_type="request",
                    original_name=original_name,
                    stored_name=stored_name,
                    uploaded_by_user_id=user_id,
                )

        db.commit()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        db.rollback()
        for path in created_paths:
            if os.path.exists(path):
                os.remove(path)
        flash(str(error) or "Не удалось сохранить общий запрос.", "danger")
    else:
        records_count = len(result["record_ids"])
        message = (
            f"Общий запрос сохранён для {records_count} строк; "
            f"статус «{RECORD_STATUS_LABELS['request_sent']}» установлен "
            f"у {result['status_changed_count']}."
        )
        if has_file:
            message += " Документ добавлен в каждую строку."
        flash(message, "success")
    finally:
        db.close()

    return _plan_redirect(plan_id, None, category)


@investmap_bp.route(
    "/investmap/updates/records/<int:record_id>/documents",
    methods=["POST"],
)
@login_required
def investmap_updates_upload_document(record_id: int):
    """Загружает документ для строки актуализации."""
    if not _can_manage_investmap_updates():
        abort(403)

    plan_id_raw = (request.form.get("plan_id") or "").strip()
    document_type = (request.form.get("document_type") or "").strip()
    uploaded_file = request.files.get("document")
    user_id = session.get("user_id")

    try:
        plan_id = int(plan_id_raw)
    except ValueError:
        abort(400)

    if uploaded_file is None or not uploaded_file.filename:
        flash("Выберите файл для загрузки.", "danger")
        return redirect(
            url_for("investmap.investmap_updates_plan", plan_id=plan_id)
        )

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name:
        flash("Недопустимое имя файла.", "danger")
        return redirect(
            url_for("investmap.investmap_updates_plan", plan_id=plan_id)
        )

    stored_name = f"{uuid.uuid4().hex}_{safe_name}"
    file_path = os.path.join(INVESTMAP_UPDATES_UPLOAD_DIR, stored_name)

    db = get_db()

    try:
        uploaded_file.save(file_path)
        add_record_document(
            db,
            record_id=record_id,
            document_type=document_type,
            original_name=original_name,
            stored_name=stored_name,
            uploaded_by_user_id=user_id,
        )
        db.commit()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        db.rollback()
        if os.path.exists(file_path):
            os.remove(file_path)
        flash(str(error) or "Не удалось загрузить документ.", "danger")
    else:
        flash("Документ загружен.", "success")
    finally:
        db.close()

    return redirect(
        url_for("investmap.investmap_updates_plan", plan_id=plan_id)
    )


@investmap_bp.route(
    "/investmap/updates/documents/<int:document_id>/download"
)
@login_required
def investmap_updates_download_document(document_id: int):
    """Скачивает документ строки актуализации."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    document = db.execute(
        """
        SELECT id, stored_name, original_name
        FROM investmap_update_documents
        WHERE id = ?
        """,
        (document_id,),
    ).fetchone()

    if document is None:
        abort(404)

    file_path = os.path.join(
        INVESTMAP_UPDATES_UPLOAD_DIR,
        document["stored_name"],
    )
    if not os.path.isfile(file_path):
        abort(404)

    return send_file(
        file_path,
        as_attachment=True,
        download_name=document["original_name"],
    )


@investmap_bp.route("/investmap/updates/plans", methods=["POST"])
@login_required
def investmap_updates_create_plan():
    """Создаёт или открывает квартальный план актуализации."""
    if not _can_manage_investmap_updates():
        abort(403)

    period_label = (request.form.get("period_label") or "").strip()
    note = (request.form.get("note") or "").strip()
    user_id = session.get("user_id")
    db = get_db()

    try:
        plan, created = create_or_get_update_plan(
            db,
            period_label=period_label,
            created_by_user_id=user_id,
            note=note,
        )
        db.commit()
    except (ValueError, sqlite3.Error) as error:
        db.rollback()
        flash(str(error) or "Не удалось создать план актуализации.", "danger")
        return redirect(url_for("investmap.investmap_updates"))

    if created:
        flash("План актуализации создан.", "success")
    else:
        flash("План за этот период уже существует.", "info")

    return redirect(
        url_for(
            "investmap.investmap_updates_plan",
            plan_id=plan["id"],
        )
    )
