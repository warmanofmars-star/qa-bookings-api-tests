"""Отличия двух спецификаций OpenAPI списком: путь в документе и суть отличия.

Нужно, чтобы падение показывало «что именно разошлось», а не два файла целиком.
"""

import json

MAX_VALUE = 120  # символов значения в строке отличия


def _short(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= MAX_VALUE else f"{text[: MAX_VALUE - 1]}…"


def _pointer(parts):
    """Путь как JSON Pointer: «/» и «~» внутри ключей экранируются (~1, ~0)."""
    escaped = (str(part).replace("~", "~0").replace("/", "~1") for part in parts)
    return "/" + "/".join(escaped) if parts else "<root>"


def spec_differences(expected, actual, parts=()):
    """Все отличия actual от expected, в порядке ключей.

    Строки: «missing <путь>: <значение>» — нет в actual; «unexpected <путь>: …» —
    лишнее в actual; «changed <путь>: <было> -> <стало>» — другое значение или тип.
    Списки сравниваются поэлементно; разная длина — отличие самого списка.
    """
    if isinstance(expected, dict) and isinstance(actual, dict):
        lines = []
        for key in sorted(expected.keys() | actual.keys(), key=str):
            path = (*parts, key)
            if key not in actual:
                lines.append(f"missing {_pointer(path)}: {_short(expected[key])}")
            elif key not in expected:
                lines.append(f"unexpected {_pointer(path)}: {_short(actual[key])}")
            else:
                lines += spec_differences(expected[key], actual[key], path)
        return lines
    if isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        lines = []
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            lines += spec_differences(left, right, (*parts, index))
        return lines
    # bool — подкласс int: True и 1 — разные значения JSON, а 1 и 1.0 — одно число.
    if expected == actual and isinstance(expected, bool) == isinstance(actual, bool):
        return []
    return [f"changed {_pointer(parts)}: {_short(expected)} -> {_short(actual)}"]


def format_differences(title, lines, limit=40):
    """Заголовок и первые limit отличий; остальные — числом."""
    shown = [f"  - {line}" for line in lines[:limit]]
    if len(lines) > limit:
        shown.append(f"  … and {len(lines) - limit} more")
    return "\n".join([f"{title}: {len(lines)} difference(s)", *shown])
