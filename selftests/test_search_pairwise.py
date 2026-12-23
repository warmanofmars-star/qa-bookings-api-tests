"""Pairwise-таблица поиска (data/search_pairwise.csv): без стенда.

Таблица покрывает все пары значений, и каждая строка нужна: потеря любой
строки оставляет пару непокрытой — test_table_covers_all_pairs упадёт.

Сила строк: набор строится из PLAN (planned_set), число найденных броней
считает модель. Строка, которая находит одну бронь, сортировку и страницы
не проверяет — таблица не должна снова ослабнуть.
"""

import pytest

from data.search_pairwise import (
    FACTORS,
    all_pairs,
    missing_pairs,
    read_table,
    row_pairs,
    row_params,
)
from data.search_set import planned_set
from utils.search_model import found

ROWS = read_table()
TAG = "SrchSelftest"
SET = planned_set(TAG)


def hits(row):
    """Сколько броней набора находит строка (все страницы)."""
    params = row_params(row, TAG, SET)
    params.pop("page", None)
    params.pop("limit", None)
    return len(found(SET, row["viewer"], params))


def described(rows):
    return "\n".join(f"  {hits(row)} found: {row}" for row in rows)


def test_table_uses_only_known_values():
    wrong = [
        (n, factor, row[factor])
        for n, row in enumerate(ROWS, 1)
        for factor in FACTORS
        if row[factor] not in FACTORS[factor]
    ]
    assert not wrong, f"Unknown values (row, factor, value): {wrong}"


def test_table_covers_all_pairs():
    missing = missing_pairs(ROWS)
    assert not missing, f"{len(missing)} pair(s) not covered: {sorted(missing)}"


ROW_IDS = [f"row{n:02d}" for n in range(1, len(ROWS) + 1)]


@pytest.mark.parametrize("lost", range(len(ROWS)), ids=ROW_IDS)
def test_every_row_is_needed(lost):
    """Без любой строки покрытие неполное: значит, потерю строки тест выше заметит."""
    rest = ROWS[:lost] + ROWS[lost + 1 :]
    assert missing_pairs(rest), f"Row {lost + 1} adds no pair: {ROWS[lost]}"


def test_pairs_of_a_row():
    """Пара — значения двух разных факторов; у строки из 8 факторов их 28."""
    pairs = row_pairs(ROWS[0])
    assert len(pairs) == len(FACTORS) * (len(FACTORS) - 1) // 2
    assert pairs <= all_pairs()


@pytest.mark.parametrize("sort", FACTORS["sort"])
def test_every_sort_orders_several_bookings(sort):
    """У каждого значения sort, включая none, не меньше 3 строк с 2+ бронями."""
    rows = [row for row in ROWS if row["sort"] == sort]
    strong = [row for row in rows if hits(row) >= 2]
    message = f"sort={sort}: {len(strong)} row(s) find 2+ bookings (need 3):\n"
    assert len(strong) >= 3, message + described(rows)


def test_limit_two_rows_have_several_pages():
    """Не меньше 20 строк с limit 2 находят 3+ брони (страниц больше одной), из них 8+ — 2/last."""
    paged = [row for row in ROWS if row["paging"] != "default"]
    strong = [row for row in paged if hits(row) >= 3]
    last = [row for row in strong if row["paging"] == "2/last"]
    assert len(strong) >= 20 and len(last) >= 8, (
        f"limit 2 rows with 3+ bookings: {len(strong)} (need 20), of them 2/last: {len(last)} "
        f"(need 8):\n" + described(paged)
    )
