"""Read-only Excel export for the InvestMap RF monitor."""

from __future__ import annotations

from io import BytesIO
import sqlite3

from openpyxl import Workbook

from services.monitor_export.rows import _read_export_rows
from services.monitor_export.sheets import (
    _append_manager_summary_sheet,
    _append_overview_sheet,
    _append_rankings_sheet,
    _append_technical_sheet,
)


def build_monitor_export_xlsx(conn: sqlite3.Connection) -> BytesIO:
    """
    Формирует read-only XLSX-выгрузку мониторинга Инвесткарты РФ.

    Функция читает сохранённые API-снимки и по каждому снимку считает
    V2-оценку и рекомендации. Она не обращается к внешнему API и не
    меняет БД.
    """
    rows = _read_export_rows(conn)
    workbook = Workbook()

    _append_technical_sheet(workbook, rows)
    _append_overview_sheet(workbook, rows)
    _append_manager_summary_sheet(workbook, rows)
    _append_rankings_sheet(workbook, rows)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output
