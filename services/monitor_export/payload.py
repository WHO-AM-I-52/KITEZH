"""Очистка и разбор значений API-payload для Excel-выгрузки."""

from __future__ import annotations

from html import unescape
import json
import re
from typing import Any


_HTML_BREAK_PATTERN = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
_HTML_BLOCK_PATTERN = re.compile(
    r"</?\s*(?:p|div|li|ul|ol|strong|em|b|i|u)[^>]*>",
    re.IGNORECASE,
)
_HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
_S3_FILE_PATTERN = re.compile(
    r"S3:file_storage/[0-9a-fA-F-]{36}_"
)


def _clean_text(value: str) -> str:
    value = unescape(value)
    value = _HTML_BREAK_PATTERN.sub("\n", value)
    value = _HTML_BLOCK_PATTERN.sub("\n", value)
    value = _HTML_TAG_PATTERN.sub("", value)
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n[ \t]+", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    value = re.sub(r"[ \t]{2,}", " ", value)
    return value.strip()


def _clean_s3_file_references(value: str) -> str:
    return _S3_FILE_PATTERN.sub("", value)


def _first_text(value: Any) -> str | None:
    if isinstance(value, str):
        value = _clean_text(value)
        return value or None
    return None


def _payload_value(payload: Any, *keys: str) -> str | None:
    if not isinstance(payload, dict):
        return None

    for key in keys:
        value = _first_text(payload.get(key))
        if value:
            return value

    return None


def _flatten_payload(
    value: Any,
    path: str = "",
) -> dict[str, Any]:
    """Возвращает плоское представление JSON; списки остаются одной ячейкой."""
    if isinstance(value, dict):
        flattened: dict[str, Any] = {}

        for key in sorted(value, key=str):
            key_path = f"{path}.{key}" if path else str(key)
            flattened.update(_flatten_payload(value[key], key_path))

        return flattened

    if isinstance(value, list):
        return {path: value}

    return {path: value}


def _format_list_item(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("description", "name", "title", "value", "code", "key", "id"):
            text = _first_text(value.get(key))
            if text:
                return text
        return _clean_text(
            json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                default=str,
            )
        )

    if isinstance(value, bool):
        return "Да" if value else "Нет"

    if value is None:
        return ""

    if isinstance(value, str):
        return _clean_s3_file_references(_clean_text(value))

    return str(value).strip()


def _payload_cell_value(value: Any) -> Any:
    """Приводит API-значение к читаемому и поддерживаемому Excel-значению."""
    if value is None:
        return None

    if isinstance(value, bool):
        return "Да" if value else "Нет"

    if isinstance(value, list):
        values = [_format_list_item(item) for item in value]
        return "; ".join(item for item in values if item) or None

    if isinstance(value, dict):
        return _clean_text(
            json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                default=str,
            )
        )

    if isinstance(value, str):
        value = _clean_text(value)
        value = _clean_s3_file_references(value)
        return value or None

    return value
