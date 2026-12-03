"""Листы Excel-выгрузки мониторинга Инвесткарты РФ."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

from .constants import (
    _BOLD_FONT,
    _HEADER_FILL,
    _HEADER_FONT,
    _MANAGER_HEADERS,
    _OVERVIEW_HEADERS,
    _RANKING_HEADERS,
    _SECTION_FILL,
    _TECHNICAL_HEADERS,
    _TOTAL_FILL,
)
from .field_mask import _API_FIELD_MASK
from .payload import _payload_cell_value


def _style_header(sheet, row_number: int, headers: list[str]) -> None:
    for column_number, header in enumerate(headers, start=1):
        cell = sheet.cell(row=row_number, column=column_number, value=header)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True,
        )

    sheet.freeze_panes = f"A{row_number + 1}"


def _apply_widths(sheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def _apply_api_widths(sheet, start_column: int, api_headers: list[str]) -> None:
    for offset, field_path in enumerate(api_headers):
        header = _API_FIELD_MASK.get(field_path, field_path)
        width = min(max(len(header) + 2, 18), 42)
        sheet.column_dimensions[
            get_column_letter(start_column + offset)
        ].width = width


def _technical_api_headers(rows: list[dict[str, Any]]) -> list[str]:
    available_fields = {
        field_path
        for row in rows
        for field_path in row["api_fields"]
        if field_path
    }
    mapped_fields = [
        field_path
        for field_path in _API_FIELD_MASK
        if field_path in available_fields
    ]
    unmapped_fields = sorted(
        available_fields.difference(_API_FIELD_MASK),
        key=str.casefold,
    )
    return [*mapped_fields, *unmapped_fields]


def _append_technical_sheet(workbook: Workbook, rows: list[dict[str, Any]]) -> None:
    sheet = workbook.active
    sheet.title = "Техническая информация"

    api_headers = _technical_api_headers(rows)
    visible_api_headers = [
        _API_FIELD_MASK.get(field_path, field_path)
        for field_path in api_headers
    ]
    headers = [*_TECHNICAL_HEADERS, *visible_api_headers]

    _style_header(sheet, 1, headers)
    sheet.auto_filter.ref = (
        f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"
    )

    for row in rows:
        technical_values = [
            row["global_id"],
            row["name"] or "—",
            row["municipality"] or "—",
            row["manager_name"] or "—",
            row["assignment_source"] or "—",
            row["match_status"] or "Нет данных",
            row["open_issue"] or "—",
            row["fetched_at_utc"] or "—",
            (
                float(row["filling_level"]) / 100
                if row["filling_level"] is not None
                else None
            ),
            row["v2_value"] or "—",
        ]
        api_values = [
            _payload_cell_value(row["api_fields"].get(field_path))
            for field_path in api_headers
        ]
        sheet.append([*technical_values, *api_values])

    for cell in sheet["I"][1:]:
        cell.number_format = "0.0%"

    _apply_widths(sheet, [14, 36, 34, 32, 22, 24, 52, 25, 27, 30])
    _apply_api_widths(sheet, len(_TECHNICAL_HEADERS) + 1, api_headers)


def _append_overview_sheet(workbook: Workbook, rows: list[dict[str, Any]]) -> None:
    sheet = workbook.create_sheet("Общая информация")
    _style_header(sheet, 1, _OVERVIEW_HEADERS)
    sheet.auto_filter.ref = f"A1:E{len(rows) + 1}"

    for row in rows:
        sheet.append(
            [
                row["global_id"],
                row["name"] or "—",
                row["municipality"] or "—",
                row["manager_name"] or "—",
                (
                    float(row["filling_level"]) / 100
                    if row["filling_level"] is not None
                    else None
                ),
            ]
        )

    for cell in sheet["E"][1:]:
        cell.number_format = "0.0%"

    _apply_widths(sheet, [14, 40, 36, 32, 27])


def _append_manager_summary_sheet(
    workbook: Workbook,
    rows: list[dict[str, Any]],
) -> None:
    sheet = workbook.create_sheet("Итог по управляющим")
    _style_header(sheet, 1, _MANAGER_HEADERS)

    grouped: dict[str, list[float]] = defaultdict(list)
    counts: dict[str, int] = defaultdict(int)

    for row in rows:
        manager = row["manager_name"] or "Не назначен"
        counts[manager] += 1

        if row["filling_level"] is not None:
            grouped[manager].append(float(row["filling_level"]) / 100)

    for manager in sorted(counts, key=lambda item: item.casefold()):
        values = grouped[manager]
        average = sum(values) / len(values) if values else None
        sheet.append([manager, counts[manager], average])

    all_values = [
        float(row["filling_level"]) / 100
        for row in rows
        if row["filling_level"] is not None
    ]
    total_average = sum(all_values) / len(all_values) if all_values else None

    total_row = sheet.max_row + 1
    sheet.append(["Итого", len(rows), total_average])

    for cell in sheet[total_row]:
        cell.fill = _TOTAL_FILL
        cell.font = _BOLD_FONT

    for cell in sheet["C"][1:]:
        cell.number_format = "0.0%"

    _apply_widths(sheet, [36, 22, 30])


def _append_rankings_sheet(workbook: Workbook, rows: list[dict[str, Any]]) -> None:
    sheet = workbook.create_sheet("Лучшие и худшие площадки")

    calculated = [
        row for row in rows if row["filling_level"] is not None
    ]
    calculated.sort(key=lambda row: (-float(row["filling_level"]), row["global_id"]))
    top_ten = calculated[:10]

    below_eighty = [
        row
        for row in rows
        if row["filling_level"] is not None and row["filling_level"] < 80
    ]
    below_eighty.sort(key=lambda row: (float(row["filling_level"]), row["global_id"]))

    without_filling = [
        row for row in rows if row["filling_level"] is None
    ]
    without_filling.sort(key=lambda row: row["global_id"])

    def append_section(
        title: str,
        items: list[dict[str, Any]],
        start_row: int,
        *,
        include_recommendations: bool = False,
    ) -> int:
        title_cell = sheet.cell(row=start_row, column=1, value=title)
        title_cell.fill = _SECTION_FILL
        title_cell.font = _BOLD_FONT

        headers = _RANKING_HEADERS if include_recommendations else _RANKING_HEADERS[:3]
        _style_header(sheet, start_row + 1, headers)

        row_number = start_row + 2
        for item in items:
            sheet.cell(row=row_number, column=1, value=item["global_id"])
            filling_level = item["filling_level"]
            sheet.cell(
                row=row_number,
                column=2,
                value=(
                    float(filling_level) / 100
                    if filling_level is not None
                    else "—"
                ),
            )
            sheet.cell(
                row=row_number,
                column=3,
                value=item["manager_name"] or "Не назначен",
            )

            if include_recommendations:
                for column, key in enumerate(
                    (
                        "green_recommendations",
                        "yellow_recommendations",
                        "red_recommendations",
                    ),
                    start=4,
                ):
                    cell = sheet.cell(
                        row=row_number,
                        column=column,
                        value=item[key],
                    )
                    cell.alignment = Alignment(
                        vertical="top",
                        wrap_text=True,
                    )
            if filling_level is not None:
                sheet.cell(row=row_number, column=2).number_format = "0.0%"
            row_number += 1

        return row_number + 1

    next_row = append_section("Лучшие 10 площадок", top_ten, 1)
    next_row = append_section(
        "Площадки с заполнением ниже 80%",
        below_eighty,
        next_row,
        include_recommendations=True,
    )
    append_section(
        "Карточки без рассчитанного процента",
        without_filling,
        next_row,
    )

    sheet.freeze_panes = "A3"
    _apply_widths(sheet, [16, 30, 36, 48, 48, 48])
