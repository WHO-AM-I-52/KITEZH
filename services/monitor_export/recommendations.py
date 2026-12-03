"""Рекомендации светофора по результату оценки V2."""

from __future__ import annotations

from typing import Any


_RED_RECOMMENDATION_FIELDS = {
    "Преференциальный режим",
    "Наименование объекта преференциального режима",
    "Наименование объекта инфраструктуры поддержки",
}

_YELLOW_RECOMMENDATION_FIELDS = {
    "Стоимость, руб./год за кв. м",
    "min и max сроки аренды (если применимо), лет",
    "Свободная площадь ЗУ, га",
    "Варианты разрешенного использования",
    "Межевание земельного участка",
    "Категория земель",
}

_RENTAL_PERIOD_RECOMMENDATION = (
    "Укажите минимальный и максимальный срок аренды в годах, например: 1–49."
)


def _format_recommendation(field: str, hint: str | None) -> str:
    if field == "min и max сроки аренды (если применимо), лет":
        return _RENTAL_PERIOD_RECOMMENDATION
    if field == "Описание процедуры подачи заявки":
        return (
            "Опишите процедуру подачи заявки: порядок обращения, "
            "способ подачи заявки и порядок её рассмотрения. "
            "Рекомендуемый объём по наблюдениям — не менее 50 символов."
        )
    if hint:
        return hint
    return f'Заполните поле «{field}».'


def _partial_recommendation(field: str, hint: str | None) -> str:
    """Формирует рекомендацию для частично заполненного поля V2."""
    if hint:
        return hint

    if field.endswith("— Наличие"):
        return (
            f"Уточните значение «{field}». Если коммуникация фактически "
            "доступна, укажите «Да» и внесите подтверждённые параметры "
            "подключения: мощность, тариф, расстояние до точки подключения "
            "или иные сведения."
        )

    return (
        f"Уточните значение «{field}» и добавьте конкретные подтверждённые "
        "параметры вместо предварительной формулировки."
    )


def _traffic_light_recommendations(
    diagnostics: dict[str, Any] | None,
) -> tuple[str, str, str]:
    """Распределяет missing- и partial-поля V2 по колонкам светофора."""
    if diagnostics is None:
        return "—", "—", "—"

    green: list[str] = []
    yellow: list[str] = []
    red: list[str] = []

    for entry in diagnostics.get("missing", []):
        field = entry.get("field")
        if not field:
            continue

        recommendation = _format_recommendation(field, entry.get("hint"))
        if field in _RED_RECOMMENDATION_FIELDS:
            red.append(recommendation)
        elif field in _YELLOW_RECOMMENDATION_FIELDS:
            yellow.append(recommendation)
        else:
            green.append(recommendation)

    for entry in diagnostics.get("partial", []):
        field = entry.get("field")
        if not field:
            continue

        yellow.append(
            _partial_recommendation(field, entry.get("hint"))
        )

    return (
        "\n".join(green) or "—",
        "\n".join(yellow) or "—",
        "\n".join(red) or "—",
    )
