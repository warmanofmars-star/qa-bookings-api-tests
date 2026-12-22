"""Сравнение двух снимков GET /api/statistics (BR-10).

Абсолютные числа зависят от учебных данных и чужих броней, поэтому тесты
проверяют разницу «до» и «после» действия. Поле, не названное в ожиданиях,
меняться не должно.

    watch = StatisticsWatch(anna=user_statistics_api, admin=admin_statistics_api)
    ...действие...
    watch.assert_changes(
        anna={"total": 1, "byStatus.pending": 1, "byCategory.deluxe": 1},
        admin={"total": 1, "byStatus.pending": 1, "byCategory.deluxe": 1},
    )
"""

import math
from decimal import Decimal

# Счётные поля Statistics; scope не сравниваем — его проверяет матрица доступа.
FIELDS = (
    "total",
    "byStatus.pending",
    "byStatus.confirmed",
    "byStatus.cancelled",
    "byCategory.standard",
    "byCategory.deluxe",
    "byCategory.suite",
    "totalRevenue",
)


def take_snapshot(statistics_api):
    """Плоский снимок статистики: {"total": 5, "byStatus.pending": 2, …}."""
    response = statistics_api.get()
    assert response.status_code == 200, f"Cannot read statistics: {response.text}"
    body = response.json()
    snapshot = {}
    for field in FIELDS:
        value = body
        for part in field.split("."):
            value = value[part]
        snapshot[field] = value
    return snapshot


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _shown(value):
    """Число полностью, без экспоненты: 1234567, 160.5; не число — repr."""
    if not _is_number(value):
        return repr(value)
    if isinstance(value, int) or value.is_integer():
        return str(int(value))
    return format(Decimal(repr(value)), "f")


def _signed(number):
    return ("+" if number >= 0 else "") + _shown(number)


def change_problems(before, after, expected):
    """Строки «поле: было, стало, ожидали» для полей, изменившихся не так, как ожидали."""
    unknown = set(expected) - set(FIELDS)
    assert not unknown, f"Unknown statistics fields in the expectation: {sorted(unknown)}"
    problems = []
    for field in FIELDS:
        delta = expected.get(field, 0)
        if not (_is_number(before[field]) and _is_number(after[field])):
            problems.append(
                f"{field}: not a number — before {_shown(before[field])}, "
                f"after {_shown(after[field])}"
            )
            continue
        want = before[field] + delta
        if not math.isclose(after[field], want, abs_tol=1e-9):
            problems.append(
                f"{field}: before {_shown(before[field])}, after {_shown(after[field])}, "
                f"expected {_shown(want)} (change {_signed(delta)}), "
                f"actual change {_signed(after[field] - before[field])}"
            )
    return problems


class StatisticsWatch:
    """Снимки статистики нескольких зрителей до действия; сравнение — после."""

    def __init__(self, **apis):
        self._apis = apis
        self._before = {who: take_snapshot(api) for who, api in apis.items()}

    def assert_changes(self, **expected_by_viewer):
        """Для каждого зрителя — ожидаемые изменения; {} — ничего не меняется.

        Все расхождения всех зрителей — в одном сообщении.
        """
        assert set(expected_by_viewer) == set(self._apis), (
            f"Expectations for {sorted(expected_by_viewer)}, watched {sorted(self._apis)}"
        )
        problems = []
        for who, api in self._apis.items():
            after = take_snapshot(api)
            problems += [
                f"  {who}: {line}"
                for line in change_problems(self._before[who], after, expected_by_viewer[who])
            ]
        assert not problems, "Statistics changed not as expected:\n" + "\n".join(problems)
