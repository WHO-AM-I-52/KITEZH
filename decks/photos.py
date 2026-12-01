# -*- coding: utf-8 -*-
"""Фото площадок (decks): сохранение и безопасный доступ.

Без зависимости от Flask. В БД (поле photo_path версии площадки) хранится
только имя файла. Файлы не удаляются: старые версии площадки
продолжают ссылаться на своё фото.
"""
import os
import re
import uuid

from paths import UPLOADS_DIR

PHOTOS_DIR = os.path.join(UPLOADS_DIR, 'decks', 'photos')
MAX_PHOTO_BYTES = 25 * 1024 * 1024
ALLOWED_EXTENSIONS = ('jpg', 'jpeg', 'png')

_NAME_RE = re.compile(r'^[0-9a-f]{32}\.(jpg|png)$')
_SIGNATURES = (
    ('jpg', b'\xff\xd8\xff'),
    ('png', b'\x89PNG\r\n\x1a\n'),
)


def detect_type(data: bytes):
    """Тип изображения по сигнатуре файла: 'jpg', 'png' или None."""
    for kind, signature in _SIGNATURES:
        if data.startswith(signature):
            return kind
    return None


def save_photo(file_obj, directory=None, max_bytes=MAX_PHOTO_BYTES):
    """Сохраняет загруженное фото. Возвращает (имя_файла, None)
    либо (None, текст ошибки).

    Проверяются расширение, размер и сигнатура файла: расширение
    должно соответствовать содержимому. Имя для хранения — случайное,
    исходное имя пользователя не используется.
    """
    if not file_obj or not getattr(file_obj, 'filename', ''):
        return None, 'Файл не выбран'
    name = file_obj.filename
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in ALLOWED_EXTENSIONS:
        return None, 'Допустимые форматы фото: JPG, PNG'
    data = file_obj.read(max_bytes + 1)
    if len(data) > max_bytes:
        return None, f'Фото превышает {max_bytes / 1048576:g} МБ'
    kind = detect_type(data)
    expected = 'png' if ext == 'png' else 'jpg'
    if kind is None or kind != expected:
        return None, ('Содержимое файла не соответствует '
                      'формату JPG или PNG')
    stored = f'{uuid.uuid4().hex}.{kind}'
    folder = directory or PHOTOS_DIR
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, stored), 'wb') as fh:
        fh.write(data)
    return stored, None


def photo_abs_path(name, directory=None):
    """Полный путь к фото или None, если имя не из нашего формата.

    Защита от обхода каталога: допускаются только имена вида
    <32 hex-символа>.jpg|png.
    """
    if not isinstance(name, str) or not _NAME_RE.match(name):
        return None
    return os.path.join(directory or PHOTOS_DIR, name)
