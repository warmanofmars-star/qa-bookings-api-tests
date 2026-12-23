"""Факторы pairwise для поиска (§6), чтение готовой таблицы data/search_pairwise.csv
и перевод её строки в query-параметры.

Как получена таблица — в шапке самого файла.
"""

import csv
import itertools
from pathlib import Path

from data.search_set import FROM_INDEX, ROOM, TO_INDEX
from utils.search_model import expected_page

TABLE_FILE = Path(__file__).with_name("search_pairwise.csv")

# Порядок — как столбцы таблицы. none — параметр не передаётся.
FACTORS = {
    "viewer": ("anna", "admin"),
    "name": ("tag", "TAG"),
    "status": ("none", "pending", "confirmed", "cancelled"),
    "roomNumber": ("none", "set"),
    "checkInFrom": ("none", "boundary"),
    "checkInTo": ("none", "boundary"),
    "sort": (
        "none",
        "checkIn",
        "-checkIn",
        "createdAt",
        "-createdAt",
        "totalPrice",
        "-totalPrice",
        "name",
        "-name",
    ),
    "paging": ("default", "2/1", "2/last"),
}


def read_table(path=TABLE_FILE):
    """Строки таблицы (список словарей); строки-комментарии # пропускаются."""
    lines = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    reader = csv.DictReader(lines)
    rows = list(reader)
    assert reader.fieldnames == list(FACTORS), f"Columns {reader.fieldnames} != {list(FACTORS)}"
    return rows


def all_pairs():
    """Все пары значений двух разных факторов, которые должна покрыть таблица."""
    return {
        ((first, a), (second, b))
        for first, second in itertools.combinations(FACTORS, 2)
        for a in FACTORS[first]
        for b in FACTORS[second]
    }


def row_pairs(row):
    return {
        ((first, row[first]), (second, row[second]))
        for first, second in itertools.combinations(FACTORS, 2)
    }


def missing_pairs(rows):
    """Пары, которых нет ни в одной строке."""
    covered = set().union(*(row_pairs(row) for row in rows))
    return all_pairs() - covered


def row_params(row, tag, bookings):
    """Строка таблицы → query-параметры (значения — в шапке CSV).

    bookings — брони набора в порядке PLAN: границы дат и последняя страница по модели.
    """
    params = {"name": tag if row["name"] == "tag" else tag.swapcase()}
    if row["status"] != "none":
        params["status"] = row["status"]
    if row["roomNumber"] == "set":
        params["roomNumber"] = ROOM
    if row["checkInFrom"] == "boundary":
        params["checkInFrom"] = bookings[FROM_INDEX].check_in
    if row["checkInTo"] == "boundary":
        params["checkInTo"] = bookings[TO_INDEX].check_in
    if row["sort"] != "none":
        params["sort"] = row["sort"]
    if row["paging"] != "default":
        limit, page = row["paging"].split("/")
        params["limit"] = int(limit)
        if page == "last":
            # Последняя страница по модели; при пустом результате — первая
            # (страница за последней — открытый вопрос, не проверяем).
            last = expected_page(bookings, row["viewer"], params).total_pages
            page = last or 1
        params["page"] = int(page)
    return params
