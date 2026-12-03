"""Заголовки, подписи и стили Excel-выгрузки мониторинга."""

from __future__ import annotations

from openpyxl.styles import Font, PatternFill


_TECHNICAL_HEADERS = [
    "Global ID",
    "Наименование",
    "Муниципалитет",
    "Территориальный управляющий",
    "Источник назначения",
    "Статус сопоставления",
    "Открытая проблема",
    "Дата последнего snapshot",
    "Средний процент заполнения",
    "V2-оценка и дата анализа",
]


_OVERVIEW_HEADERS = [
    "Global ID",
    "Наименование",
    "Муниципалитет",
    "Территориальный управляющий",
    "Средний процент заполнения",
]

_MANAGER_HEADERS = [
    "Территориальный управляющий",
    "Количество карточек",
    "Средний процент заполнения",
]

_RANKING_HEADERS = [
    "Global ID",
    "Средний процент заполнения",
    "Территориальный управляющий",
    "🟢 Повысит % заполняемости",
    "🟡 Может повлиять на % заполняемости",
    "🔴 Влияние на % не подтверждено",
]

_STATUS_LABELS = {
    "matched": "Сопоставлено",
    "manual": "Назначено вручную",
    "unmatched": "Не найдено",
    "ambiguous": "Неоднозначно",
}

_SOURCE_LABELS = {
    "auto": "Автоматическое",
    "automatic": "Автоматическое",
    "api_contact_person": "Контактное лицо API",
    "manual": "Ручное",
}

_ISSUE_LABELS = {
    "unmatched": "Не найдено правило",
    "ambiguous": "Несколько правил",
}

_HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
_SECTION_FILL = PatternFill("solid", fgColor="D9EAF7")
_TOTAL_FILL = PatternFill("solid", fgColor="E2F0D9")
_HEADER_FONT = Font(color="FFFFFF", bold=True)
_BOLD_FONT = Font(bold=True)
