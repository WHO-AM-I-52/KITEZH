# -*- coding: utf-8 -*-
"""Отдельные наборы объектов региона на карте: лоты ДОМ.РФ и частные площадки.

Эти объекты не входят в реестр мониторинга. При каждом сканировании список
читается заново из публичного поиска Инвесткарты РФ: найденные записываются,
пропавшие удаляются. Реестр и его таблицы не изменяются.

Категории:
- domrf — лоты ДОМ.РФ (getfullinfo площадок отвечает 404, domrfobject — 200);
- private — площадки собственников с isPrivate = true, которых нет в реестре.

API-запросы выполняются без открытой транзакции SQLite; результат
записывается одной короткой транзакцией.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from services.investmap_rf_client import (
    InvestmapRfClientError,
    InvestmapRfNotFoundError,
    fetch_card,
)

logger = logging.getLogger(__name__)

REGION_CODE = 52
API_HOST = "investmapapi.economy.gov.ru"
SEARCH_PATH = "/investrussia/map/v1/baseinvestmentobject/search"
DOMRF_PATH = "/investrussia/map/v1/domrfobject/getfullinfo?domRfObjectId={}"
PINNED_SHA256_ENV = "INVESTMAP_RF_PINNED_SHA256"
_X509_V_ERR_CERT_HAS_EXPIRED = 10

CATEGORY_DOMRF = "domrf"
CATEGORY_PRIVATE = "private"
CATEGORIES = (CATEGORY_DOMRF, CATEGORY_PRIVATE)
CATEGORY_LABELS = {
    CATEGORY_DOMRF: "Лоты ДОМ.РФ",
    CATEGORY_PRIVATE: "Частные площадки",
}

# Область карты, заведомо покрывающая весь регион, и параметры раскрытия
# склеенных точек (несколько объектов в одном месте).
WIDE_BOX = {
    "boxTopLeftLat": 60.0,
    "boxTopLeftLong": 38.0,
    "boxBottomRightLat": 50.0,
    "boxBottomRightLong": 54.0,
}
ZOOM_WIDE = 16
ZOOM_CELL = 20
CELL_DELTA = 0.003
SEARCH_PAUSE_SECONDS = 0.2
CARD_PAUSE_SECONDS = 0.3
MIN_REGISTRY_COVERAGE = 0.8
MIN_GAP_MINUTES = 30

_KIND_FLAGS = (
    "isPreferentialVisibility",
    "isSupportMeasuresVisibility",
    "isOtherVisibility",
)
_HEAVY_KEYS = ("objectPhotos", "photos")
_PERSONAL_MARK = "физического лица"

_refresh_lock = threading.Lock()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_utc(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Таблицы
# --------------------------------------------------------------------------

def ensure_tables(conn) -> None:
    """Создаёт таблицы наборов, если их ещё нет. commit выполняет вызывающий."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS investmap_rf_external_objects (
            category TEXT NOT NULL
                CHECK (category IN ('domrf', 'private')),
            global_id INTEGER NOT NULL,
            name TEXT,
            payload_json TEXT NOT NULL,
            first_seen_at_utc TEXT NOT NULL,
            last_seen_at_utc TEXT NOT NULL,
            PRIMARY KEY (category, global_id)
        );

        CREATE TABLE IF NOT EXISTS investmap_rf_external_scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at_utc TEXT NOT NULL,
            finished_at_utc TEXT,
            status TEXT NOT NULL
                CHECK (status IN ('running', 'completed', 'failed')),
            found_count INTEGER,
            domrf_count INTEGER,
            private_count INTEGER,
            regular_candidates_count INTEGER,
            errors_count INTEGER,
            pruned INTEGER,
            error_message TEXT
        );
        """
    )


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def _pinned_fingerprints() -> frozenset[str]:
    raw = os.environ.get(PINNED_SHA256_ENV, "")
    values = set()
    for item in raw.replace(";", ",").split(","):
        value = item.strip().lower().replace(":", "")
        if len(value) == 64 and all(ch in "0123456789abcdef" for ch in value):
            values.add(value)
    return frozenset(values)


def _request_once(method, path, payload, headers, timeout):
    fingerprints = _pinned_fingerprints()

    for verified in (True, False):
        context = ssl.create_default_context()
        if not verified:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE

        connection = http.client.HTTPSConnection(
            API_HOST, 443, timeout=timeout, context=context
        )
        try:
            try:
                connection.connect()
            except ssl.SSLCertVerificationError as exc:
                expired = exc.verify_code == _X509_V_ERR_CERT_HAS_EXPIRED
                if verified and expired and fingerprints:
                    continue
                raise InvestmapRfClientError(
                    f"Сертификат сервера API не прошёл проверку: {exc}."
                ) from exc

            if not verified:
                der = connection.sock.getpeercert(binary_form=True) or b""
                if hashlib.sha256(der).hexdigest() not in fingerprints:
                    raise InvestmapRfClientError(
                        "Отпечаток сертификата сервера API не закреплён в "
                        f"{PINNED_SHA256_ENV}."
                    )

            connection.request(method, path, body=payload, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    raise InvestmapRfClientError("Не удалось установить соединение с API.")


def _http_json(
    method: str,
    path: str,
    body: Any = None,
    *,
    timeout: int = 30,
    retry_delays: tuple[float, ...] = (1.0, 3.0),
    sleep: Callable[[float], None] = time.sleep,
) -> Any:
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Accept": "application/json",
        "Origin": "https://invest.gov.ru",
        "Referer": "https://invest.gov.ru/",
        "User-Agent": "KITEZH/1.0 read-only monitor",
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"

    last_error: Exception | None = None

    for attempt in range(len(retry_delays) + 1):
        try:
            status, text = _request_once(method, path, payload, headers, timeout)
        except InvestmapRfClientError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            last_error = exc
        else:
            if status in {500, 502, 503, 504}:
                last_error = InvestmapRfClientError(f"HTTP {status}")
            elif status == 404:
                raise InvestmapRfNotFoundError("Внешний API не нашёл объект.")
            elif status >= 400:
                raise InvestmapRfClientError(f"Внешний API вернул HTTP {status}.")
            else:
                try:
                    return json.loads(text)
                except ValueError as exc:
                    raise InvestmapRfClientError(
                        "Внешний API вернул некорректный JSON."
                    ) from exc

        if attempt < len(retry_delays):
            sleep(retry_delays[attempt])

    raise InvestmapRfClientError(f"Не удалось выполнить запрос к API: {last_error}")


def search_post(body: dict[str, Any]) -> Any:
    return _http_json("POST", SEARCH_PATH, body)


def fetch_domrf_object(global_id: int) -> dict[str, Any] | None:
    """Возвращает карточку лота ДОМ.РФ или None, если лота нет."""
    try:
        data = _http_json("GET", DOMRF_PATH.format(int(global_id)))
    except InvestmapRfNotFoundError:
        return None
    return data if isinstance(data, dict) else None


# --------------------------------------------------------------------------
# Поиск ID региона
# --------------------------------------------------------------------------

def build_search_body(
    kind_flag: str,
    region: int,
    box: dict[str, float],
    zoom: int,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "formatSiteIds": [], "typeSiteIds": [],
        "preferentialTreatmentSiteIds": [],
        "supportInfrastructureObjectIds": [],
        "regionIds": [region], "transactionFormIds": [],
        "areaMinLandArea": 0, "areaMinPropertyComplex": 0,
        "areaMaxLandArea": None, "areaMaxPropertyComplex": None,
        "areaMin": 0, "areaMax": None, "costObjectMin": 0,
        "costObjectMax": None,
        "isPreferentialVisibility": False,
        "isSupportMeasuresVisibility": False,
        "isOtherVisibility": False,
        "isPriorityVisibility": False,
        "isInvestmentPlatformsWithoutPriceVisibility": True,
        "isFavoritesVisibility": False, "landCategories": [],
        "disableRegionClustering": True,
        "powerAvailability": [], "powerMinFreePower": 0,
        "powerMaxFreePower": None, "gasAvailability": [],
        "gasMinFreePower": 0, "gasMaxFreePower": None,
        "waterAvailability": [], "waterMinFreePower": 0,
        "waterMaxFreePower": None, "waterDisposalAvailability": [],
        "waterDisposalMinFreePower": 0, "waterDisposalMaxFreePower": None,
        "heatAvailability": [], "heatMinFreePower": 0,
        "heatMaxFreePower": None, "accessRoadsAvailability": False,
        "accessRoadsUnavailability": False, "railwayAvailability": False,
        "railwayUnavailability": False, "truckParkingAvailability": False,
        "truckParkingUnavailability": False, "formsOwnership": [],
        "zoomLevel": zoom, "excludedPointsIds": [], "nativePointsIds": [],
    }
    body.update(box)
    body[kind_flag] = True
    return body


def _as_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def search_region_ids(
    post: Callable[[dict[str, Any]], Any],
    *,
    region: int = REGION_CODE,
    sleep: Callable[[float], None] = time.sleep,
    pause: float = SEARCH_PAUSE_SECONDS,
) -> set[int]:
    """Возвращает ID объектов региона, включая раскрытые склеенные точки."""
    ids: set[int] = set()
    cells: dict[tuple[float, float], tuple[float, float]] = {}

    for flag in _KIND_FLAGS:
        items = _as_list(post(build_search_body(flag, region, WIDE_BOX, ZOOM_WIDE)))
        for item in items:
            global_id = _int_or_none(item.get("globalId"))
            if global_id is not None:
                ids.add(global_id)

            grouped = global_id is None or (_int_or_none(item.get("count")) or 1) > 1
            lat, lon = item.get("latitude"), item.get("longitude")
            if (
                grouped
                and isinstance(lat, (int, float))
                and isinstance(lon, (int, float))
                and not isinstance(lat, bool)
                and not isinstance(lon, bool)
            ):
                cells[(round(lat, 6), round(lon, 6))] = (float(lat), float(lon))
        sleep(pause)

    for lat, lon in cells.values():
        box = {
            "boxTopLeftLat": lat + CELL_DELTA,
            "boxTopLeftLong": lon - CELL_DELTA,
            "boxBottomRightLat": lat - CELL_DELTA,
            "boxBottomRightLong": lon + CELL_DELTA,
        }
        for flag in _KIND_FLAGS:
            for item in _as_list(post(build_search_body(flag, region, box, ZOOM_CELL))):
                global_id = _int_or_none(item.get("globalId"))
                if global_id is not None:
                    ids.add(global_id)
            sleep(pause)

    return ids


# --------------------------------------------------------------------------
# Классификация
# --------------------------------------------------------------------------

def _slim_payload(payload: dict[str, Any]) -> dict[str, Any]:
    slim = dict(payload)
    for key in _HEAVY_KEYS:
        value = slim.get(key)
        if isinstance(value, list):
            slim[key] = {"count": len(value)}
    return slim


def classify_new_ids(
    new_ids: set[int] | list[int],
    *,
    region: int = REGION_CODE,
    fetch_platform: Callable[[int], Any] = fetch_card,
    fetch_domrf: Callable[[int], dict[str, Any] | None] = fetch_domrf_object,
    sleep: Callable[[float], None] = time.sleep,
    pause: float = CARD_PAUSE_SECONDS,
) -> dict[str, Any]:
    """Разбирает ID, которых нет в реестре, по категориям."""
    result: dict[str, Any] = {
        CATEGORY_DOMRF: {},
        CATEGORY_PRIVATE: {},
        "regular_candidates": [],
        "ignored": [],
        "errors": [],
    }

    for global_id in sorted(new_ids):
        try:
            try:
                card = fetch_platform(global_id)
            except InvestmapRfNotFoundError:
                card = None

            if card is not None:
                payload = card.payload
                if card.region_code is not None and card.region_code != region:
                    result["ignored"].append(global_id)
                elif payload.get("isPrivate") is True:
                    result[CATEGORY_PRIVATE][global_id] = _slim_payload(payload)
                elif payload.get("siteStatus") == "Free":
                    result["regular_candidates"].append(global_id)
                else:
                    result["ignored"].append(global_id)
            else:
                lot = fetch_domrf(global_id)
                if lot is not None and _int_or_none(lot.get("regionCode")) == region:
                    result[CATEGORY_DOMRF][global_id] = _slim_payload(lot)
                else:
                    result["ignored"].append(global_id)
        except Exception as exc:  # noqa: BLE001 - ошибка одного объекта не прерывает скан
            logger.warning("Внешний объект %s не прочитан: %s", global_id, exc)
            result["errors"].append(global_id)

        sleep(pause)

    return result


def _object_name(category: str, global_id: int, payload: dict[str, Any]) -> str:
    if category == CATEGORY_PRIVATE:
        value = payload.get("siteName") or payload.get("adressObject")
    else:
        value = payload.get("addressObject")
    text = str(value).strip() if value else ""
    return text[:300] if text else f"Объект {global_id}"


# --------------------------------------------------------------------------
# Запись и чтение
# --------------------------------------------------------------------------

def _read_registry_ids(conn) -> tuple[set[int], set[int]]:
    rows = conn.execute(
        "SELECT global_id, is_active FROM investmap_rf_monitored_cards"
    ).fetchall()
    all_ids = {int(row[0]) for row in rows}
    active_ids = {int(row[0]) for row in rows if int(row[1]) == 1}
    return all_ids, active_ids


def _apply_results(
    conn,
    classified: dict[str, Any],
    *,
    prune: bool,
    now_text: str,
) -> None:
    for category in CATEGORIES:
        found = classified[category]

        for global_id, payload in found.items():
            conn.execute(
                """
                INSERT INTO investmap_rf_external_objects (
                    category, global_id, name, payload_json,
                    first_seen_at_utc, last_seen_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (category, global_id) DO UPDATE SET
                    name = excluded.name,
                    payload_json = excluded.payload_json,
                    last_seen_at_utc = excluded.last_seen_at_utc
                """,
                (
                    category,
                    global_id,
                    _object_name(category, global_id, payload),
                    json.dumps(payload, ensure_ascii=False),
                    now_text,
                    now_text,
                ),
            )

        if prune:
            existing = [
                int(row[0])
                for row in conn.execute(
                    "SELECT global_id FROM investmap_rf_external_objects "
                    "WHERE category = ?",
                    (category,),
                ).fetchall()
            ]
            for global_id in existing:
                if global_id not in found:
                    conn.execute(
                        "DELETE FROM investmap_rf_external_objects "
                        "WHERE category = ? AND global_id = ?",
                        (category, global_id),
                    )


def refresh_external_objects(
    get_connection: Callable[[], Any],
    *,
    region: int = REGION_CODE,
    now: datetime | None = None,
    post: Callable[[dict[str, Any]], Any] | None = None,
    fetch_platform: Callable[[int], Any] | None = None,
    fetch_domrf: Callable[[int], dict[str, Any] | None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Сканирует регион и перезаписывает наборы ДОМ.РФ и частных площадок.

    Удаление пропавших записей выполняется только после полного и
    правдоподобного скана: без ошибок чтения объектов и если поиск нашёл
    не менее MIN_REGISTRY_COVERAGE активных карточек реестра.
    """
    started_text = _utc_text(now or _utc_now())

    conn = get_connection()
    try:
        ensure_tables(conn)
        all_registry_ids, active_ids = _read_registry_ids(conn)
        cursor = conn.execute(
            "INSERT INTO investmap_rf_external_scans (started_at_utc, status) "
            "VALUES (?, 'running')",
            (started_text,),
        )
        scan_id = int(cursor.lastrowid)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    try:
        found_ids = search_region_ids(
            post or search_post, region=region, sleep=sleep
        )
        new_ids = found_ids - all_registry_ids
        classified = classify_new_ids(
            new_ids,
            region=region,
            fetch_platform=fetch_platform or fetch_card,
            fetch_domrf=fetch_domrf or fetch_domrf_object,
            sleep=sleep,
        )

        coverage_ok = (
            not active_ids
            or len(found_ids & active_ids) / len(active_ids) >= MIN_REGISTRY_COVERAGE
        )
        prune = coverage_ok and not classified["errors"]
        finished_text = _utc_text(now or _utc_now())

        conn = get_connection()
        try:
            ensure_tables(conn)
            _apply_results(conn, classified, prune=prune, now_text=finished_text)
            conn.execute(
                """
                UPDATE investmap_rf_external_scans
                SET finished_at_utc = ?, status = 'completed',
                    found_count = ?, domrf_count = ?, private_count = ?,
                    regular_candidates_count = ?, errors_count = ?, pruned = ?
                WHERE id = ?
                """,
                (
                    finished_text,
                    len(found_ids),
                    len(classified[CATEGORY_DOMRF]),
                    len(classified[CATEGORY_PRIVATE]),
                    len(classified["regular_candidates"]),
                    len(classified["errors"]),
                    int(prune),
                    scan_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return {
            "status": "completed",
            "scan_id": scan_id,
            "found": len(found_ids),
            "domrf": len(classified[CATEGORY_DOMRF]),
            "private": len(classified[CATEGORY_PRIVATE]),
            "regular_candidates": classified["regular_candidates"],
            "errors": len(classified["errors"]),
            "pruned": prune,
            "error": None,
        }

    except Exception as exc:  # noqa: BLE001
        message = f"{type(exc).__name__}: {exc}"[:500]
        logger.exception("Сканирование объектов региона не выполнено.")
        try:
            conn = get_connection()
            try:
                conn.execute(
                    "UPDATE investmap_rf_external_scans "
                    "SET finished_at_utc = ?, status = 'failed', error_message = ? "
                    "WHERE id = ?",
                    (_utc_text(_utc_now()), message, scan_id),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:  # noqa: BLE001
            logger.exception("Не удалось сохранить ошибку сканирования.")

        return {"status": "failed", "scan_id": scan_id, "error": message}


def _mask_personal_data(category: str, payload: dict[str, Any]) -> dict[str, Any]:
    if category != CATEGORY_PRIVATE:
        return payload

    text = json.dumps(payload.get("objectOwnershipFormat"), ensure_ascii=False)
    if _PERSONAL_MARK not in text:
        return payload

    masked = dict(payload)
    if "nameOwner" in masked:
        masked["nameOwner"] = "Физическое лицо"
    masked.pop("inn", None)
    return masked


def get_external_objects(conn) -> dict[str, Any]:
    """Возвращает наборы и сведения о последнем сканировании."""
    ensure_tables(conn)

    result: dict[str, Any] = {
        category: {"label": CATEGORY_LABELS[category], "count": 0, "items": []}
        for category in CATEGORIES
    }

    rows = conn.execute(
        """
        SELECT category, global_id, name, payload_json,
               first_seen_at_utc, last_seen_at_utc
        FROM investmap_rf_external_objects
        ORDER BY category, global_id
        """
    ).fetchall()

    for row in rows:
        category = row[0]
        if category not in result:
            continue
        try:
            payload = json.loads(row[3])
        except ValueError:
            payload = {}

        result[category]["items"].append(
            {
                "global_id": int(row[1]),
                "name": row[2],
                "payload": _mask_personal_data(category, payload),
                "first_seen_at_utc": row[4],
                "last_seen_at_utc": row[5],
            }
        )
        result[category]["count"] += 1

    scan = conn.execute(
        """
        SELECT id, started_at_utc, finished_at_utc, status, found_count,
               errors_count, pruned, error_message
        FROM investmap_rf_external_scans
        ORDER BY id DESC LIMIT 1
        """
    ).fetchone()
    result["last_scan"] = (
        {
            "id": int(scan[0]),
            "started_at_utc": scan[1],
            "finished_at_utc": scan[2],
            "status": scan[3],
            "found_count": scan[4],
            "errors_count": scan[5],
            "pruned": bool(scan[6]) if scan[6] is not None else None,
            "error": scan[7],
        }
        if scan is not None
        else None
    )
    return result


# --------------------------------------------------------------------------
# Фоновый запуск
# --------------------------------------------------------------------------

def is_refresh_running() -> bool:
    return _refresh_lock.locked()


def start_background_refresh(get_connection: Callable[[], Any], **kwargs: Any) -> bool:
    """Запускает сканирование в отдельном потоке; False, если оно уже идёт."""
    if not _refresh_lock.acquire(blocking=False):
        return False

    def _run() -> None:
        try:
            refresh_external_objects(get_connection, **kwargs)
        except Exception:  # noqa: BLE001
            logger.exception("Фоновое сканирование объектов региона завершилось ошибкой.")
        finally:
            _refresh_lock.release()

    try:
        threading.Thread(
            target=_run, name="investmap-external-refresh", daemon=True
        ).start()
    except Exception:
        _refresh_lock.release()
        raise

    return True


def maybe_refresh_external_objects(
    get_connection: Callable[[], Any],
    *,
    force: bool = False,
    now: datetime | None = None,
    min_gap_minutes: int = MIN_GAP_MINUTES,
    starter: Callable[[Callable[[], Any]], bool] | None = None,
) -> bool:
    """Запускает сканирование вместе с ежедневной синхронизацией.

    force=True — вызывается, когда создан ежедневный запуск. Без force скан
    стартует только если ни одного успешного скана ещё не было.
    Повторные запуски чаще, чем раз в min_gap_minutes, подавляются.
    """
    if _refresh_lock.locked():
        return False

    current = now or _utc_now()

    conn = get_connection()
    try:
        ensure_tables(conn)
        conn.commit()
        row = conn.execute(
            """
            SELECT
                MAX(CASE WHEN status = 'completed' THEN finished_at_utc END),
                MAX(started_at_utc)
            FROM investmap_rf_external_scans
            """
        ).fetchone()
    finally:
        conn.close()

    last_completed, last_started = row[0], row[1]

    if not force and last_completed is not None:
        return False

    started_at = _parse_utc(last_started)
    if started_at is not None and current - started_at < timedelta(minutes=min_gap_minutes):
        return False

    return (starter or start_background_refresh)(get_connection)
