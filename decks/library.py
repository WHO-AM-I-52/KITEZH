# decks/library.py — библиотека площадок и их версий (модуль подборок).
#
# Контракт как в contracts/repository.py: функции получают conn
# (sqlite3, row_factory = sqlite3.Row); commit/rollback делает вызывающий код.
# Площадки и версии не удаляются: площадку можно деактивировать.
# Каждая правка площадки создаёт новую версию; текущую версию можно выбрать
# (в том числе откатиться на прежнюю).

import re
from datetime import datetime, timedelta, timezone

from decks.investmap_mapping import format_number

TEXT_FIELDS = (
    'title', 'address', 'municipality', 'area_text', 'site_type',
    'ownership_form', 'provision_form', 'land_category', 'cadastral_numbers',
    'electricity_note', 'gas_note', 'water_note', 'sewage_note',
    'functional_zoning', 'territorial_zone', 'vri', 'zouit', 'description',
    'info_url', 'photo_path', 'source_note',
)
ENGINEERING_KEYS = ('electricity', 'gas', 'water', 'sewage')
# Код статуса -> подпись в интерфейсе (порядок = порядок в списках выбора).
# Объёмы и мощности указываются текстом в полях *_note.
ENGINEERING_STATUS_LABELS = {
    'unknown': 'Требуется уточнение',
    'available': 'Есть',
    'possible': 'Возможно подключение',
    'planned': 'Получены ТУ',
    'none': 'Отсутствует',
}
ENGINEERING_STATUSES = tuple(ENGINEERING_STATUS_LABELS)

# Вид объекта: земельный участок, здание, помещение (подписи — decks/labels.py).
OBJECT_KINDS = ('land', 'building', 'room')
DEFAULT_OBJECT_KIND = 'land'

# Все редактируемые поля версии (порядок = порядок колонок в INSERT).
VERSION_FIELDS = (
    TEXT_FIELDS[:3] + ('district_id', 'area_ha') + TEXT_FIELDS[3:]
    + tuple(f'{k}_status' for k in ENGINEERING_KEYS)
    + ('object_kind',)
)

MSK = timezone(timedelta(hours=3))

# Площадь в гектарах: «~ 3,86 Га», «3.86 га», «1 234,5 гектара».
# Другие единицы (кв. м) и диапазоны под шаблон не подходят.
_AREA_HA_RE = re.compile(
    r'^\s*~?\s*(\d[\d\s]*(?:[.,]\d+)?)\s*(?:га|гектар\w*)\.?\s*$',
    re.IGNORECASE)


class LibraryError(ValueError):
    """Ошибка данных или операции библиотеки; текст показывается пользователю."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def _to_float(value, field):
    if value in (None, ''):
        return None
    try:
        return float(str(value).strip().replace(',', '.'))
    except ValueError:
        raise LibraryError(f'Некорректное число в поле «{field}»')


def _to_int(value, field):
    if value in (None, ''):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise LibraryError(f'Некорректное значение в поле «{field}»')


def normalize_area_text(value):
    """Площадь текстом со знаком «~» перед числом: «3,86 Га» -> «~ 3,86 Га».

    Пустое значение -> None. Текст без цифр остаётся как есть. Повторный
    вызов результат не меняет.
    """
    text = str(value).strip() if value is not None else ''
    if not text:
        return None
    if not any(ch.isdigit() for ch in text):
        return text
    return '~ ' + text.lstrip('~ ').strip()


def parse_area_ha(text):
    """Площадь в гектарах из текста («~ 3,86 Га» -> 3.86) или None.

    Площадь в кв. м, диапазоны и нераспознанный текст дают None.
    """
    match = _AREA_HA_RE.match(text or '')
    if not match:
        return None
    number = re.sub(r'\s', '', match.group(1)).replace(',', '.')
    try:
        value = round(float(number), 4)
    except ValueError:
        return None
    return value if value > 0 else None


def clean_version_data(data: dict) -> dict:
    """Приводит данные формы к значениям колонок; пустые строки -> None.

    Площадь вводится одним полем area_text. Перед числом ставится «~», а
    area_ha (для фильтра) вычисляется из текста. Если текст пуст, а area_ha
    передан (старые записи), текст строится из area_ha.
    """
    out = {}
    for f in VERSION_FIELDS:
        v = data.get(f)
        if f == 'district_id':
            v = _to_int(v, 'Район')
        elif f == 'area_ha':
            v = _to_float(v, 'Площадь, га')
        elif f == 'object_kind':
            v = (str(v).strip() if v is not None else '') or DEFAULT_OBJECT_KIND
            if v not in OBJECT_KINDS:
                raise LibraryError('Некорректный вид объекта')
        elif f.endswith('_status') and f[:-7] in ENGINEERING_KEYS:
            v = (v or 'unknown')
            if v not in ENGINEERING_STATUSES:
                raise LibraryError('Некорректный статус инженерного обеспечения')
        elif f == 'area_text':
            v = normalize_area_text(v)
        else:
            v = (str(v).strip() if v is not None else None) or None
        out[f] = v
    if out['area_text']:
        out['area_ha'] = parse_area_ha(out['area_text'])
    elif out['area_ha'] is not None:
        out['area_text'] = '~ ' + format_number(out['area_ha'], True) + ' Га'
    if not out['title']:
        raise LibraryError('Укажите название площадки')
    return out


def _insert_version(conn, site_id, data, version_no, user_id, comment):
    cols = ('site_id', 'version_no') + VERSION_FIELDS + (
        'change_comment', 'created_by', 'created_at')
    vals = [site_id, version_no] + [data[f] for f in VERSION_FIELDS] + [
        (comment or '').strip() or None, user_id, _now()]
    cur = conn.execute(
        f"INSERT INTO site_slide_versions ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' for _ in cols)})", vals)
    return cur.lastrowid


def create_site(conn, data: dict, user_id: int, comment=None):
    """Новая площадка с версией 1. Возвращает (site_id, version_id)."""
    clean = clean_version_data(data)
    cur = conn.execute(
        "INSERT INTO site_slides (is_active, created_by, created_at) "
        "VALUES (1, ?, ?)", (user_id, _now()))
    site_id = cur.lastrowid
    version_id = _insert_version(conn, site_id, clean, 1, user_id, comment)
    conn.execute(
        "UPDATE site_slides SET current_version_id=? WHERE id=?",
        (version_id, site_id))
    return site_id, version_id


def get_version(conn, version_id: int):
    return conn.execute(
        "SELECT * FROM site_slide_versions WHERE id=?", (version_id,)
    ).fetchone()


def get_site(conn, site_id: int):
    """Площадка с данными текущей версии (id в строке = id версии)."""
    return conn.execute(
        """SELECT s.is_active, v.*, d.name AS district_name
           FROM site_slides s
           JOIN site_slide_versions v ON v.id = s.current_version_id
           LEFT JOIN districts d ON d.id = v.district_id
           WHERE s.id=?""", (site_id,)
    ).fetchone()


def list_versions(conn, site_id: int):
    """Версии площадки, новые сверху; is_current отмечает текущую."""
    return conn.execute(
        """SELECT v.*, u.full_name AS author_name,
                  (v.id = s.current_version_id) AS is_current
           FROM site_slide_versions v
           JOIN site_slides s ON s.id = v.site_id
           LEFT JOIN users u ON u.id = v.created_by
           WHERE v.site_id=? ORDER BY v.version_no DESC""", (site_id,)
    ).fetchall()


def add_version(conn, site_id: int, changes: dict, user_id: int,
                comment=None, make_current=True) -> int:
    """Новая версия: данные текущей версии с наложенными changes.

    Если в changes есть area_ha, а area_text нет, текст площади
    перестраивается из нового area_ha (иначе старый текст перебил бы число).
    """
    site = get_site(conn, site_id)
    if site is None:
        raise LibraryError('Площадка не найдена')
    merged = {f: site[f] for f in VERSION_FIELDS}
    changes = {k: v for k, v in changes.items() if k in VERSION_FIELDS}
    if 'area_ha' in changes and 'area_text' not in changes:
        merged['area_text'] = None
    merged.update(changes)
    clean = clean_version_data(merged)
    next_no = conn.execute(
        "SELECT COALESCE(MAX(version_no), 0) + 1 FROM site_slide_versions "
        "WHERE site_id=?", (site_id,)).fetchone()[0]
    version_id = _insert_version(conn, site_id, clean, next_no, user_id, comment)
    if make_current:
        set_current_version(conn, site_id, version_id)
    return version_id


def set_current_version(conn, site_id: int, version_id: int):
    """Выбор текущей версии (в том числе откат на прежнюю)."""
    row = conn.execute(
        "SELECT 1 FROM site_slide_versions WHERE id=? AND site_id=?",
        (version_id, site_id)).fetchone()
    if row is None:
        raise LibraryError('Версия не относится к этой площадке')
    conn.execute(
        "UPDATE site_slides SET current_version_id=? WHERE id=?",
        (version_id, site_id))


def set_active(conn, site_id: int, active: bool):
    """Деактивация вместо удаления: площадка пропадает из выбора."""
    conn.execute(
        "UPDATE site_slides SET is_active=? WHERE id=?",
        (1 if active else 0, site_id))


def list_sites(conn, filters: dict = None, include_inactive=False):
    """Площадки с данными текущей версии.

    Фильтры: q (подстрока без учёта регистра, в т.ч. кириллицы), district_id,
    site_type, area_min, area_max (га), electricity / gas / water / sewage
    (статус). Поиск q выполняется в Python: LIKE в SQLite не различает
    регистр только для ASCII.
    """
    filters = filters or {}
    where, params = [], []
    if not include_inactive:
        where.append("s.is_active=1")
    if filters.get('district_id'):
        where.append("v.district_id=?")
        params.append(_to_int(filters['district_id'], 'Район'))
    if filters.get('site_type'):
        where.append("v.site_type=?")
        params.append(filters['site_type'])
    if filters.get('area_min') not in (None, ''):
        where.append("v.area_ha >= ?")
        params.append(_to_float(filters['area_min'], 'Площадь от'))
    if filters.get('area_max') not in (None, ''):
        where.append("v.area_ha <= ?")
        params.append(_to_float(filters['area_max'], 'Площадь до'))
    for key in ENGINEERING_KEYS:
        if filters.get(key):
            where.append(f"v.{key}_status=?")
            params.append(filters[key])
    sql = """SELECT s.is_active, v.*, d.name AS district_name
             FROM site_slides s
             JOIN site_slide_versions v ON v.id = s.current_version_id
             LEFT JOIN districts d ON d.id = v.district_id"""
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY s.id DESC"
    rows = conn.execute(sql, params).fetchall()
    q = (filters.get('q') or '').strip().casefold()
    if q:
        rows = [r for r in rows if q in ' '.join(
            str(r[f] or '') for f in
            ('title', 'address', 'municipality', 'cadastral_numbers')
        ).casefold()]
    return rows


def version_label(version) -> str:
    """Подпись версии: «Площадка №21 от 30.11.2026» (дата по Москве)."""
    try:
        created = datetime.strptime(
            str(version['created_at'])[:19], '%Y-%m-%d %H:%M:%S'
        ).replace(tzinfo=timezone.utc).astimezone(MSK)
        date_part = created.strftime('%d.%m.%Y')
    except (TypeError, ValueError, KeyError):
        date_part = ''
    label = f"Площадка №{version['site_id']}"
    return f"{label} от {date_part}" if date_part else label
