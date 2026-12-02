# -*- coding: utf-8 -*-
"""Имя файла скачиваемой презентации подборки (без Flask)."""
import re

MAX_PART = 80
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _part(value):
    text = _BAD.sub(' ', str(value or ''))
    text = '_'.join(text.split()).strip('._')
    return text[:MAX_PART].strip('._')


def export_filename(request_number, request_id):
    """«Подборка_<номер>.pptx»; без номера — «Подборка_обращение_<id>.pptx».

    Недопустимые для Windows символы заменяются, пробелы — на «_».
    """
    number = _part(request_number)
    suffix = number or 'обращение_%d' % int(request_id)
    return 'Подборка_%s.pptx' % suffix
