"""Модель поиска (utils/search_model.py) на маленьком наборе: без стенда.

Ожидания выписаны вручную. Последние тесты показывают, что сравнение с моделью
ловит неверный фильтр, неверный порядок и потерянную бронь.
"""

import pytest

from utils.search_model import SearchBooking, expected_page, found, page_problems

SET = (
    SearchBooking("id0", "Bravo Tag", "anna", "pending", 7, "2030-01-05", 160, 0),
    SearchBooking("id1", "Alpha Tag.Q", "mark", "confirmed", 7, "2030-01-03", 80, 1),
    SearchBooking("id2", "Жуков TagxQ", "anna", "cancelled", 33, "2030-01-04", 140, 2),
    SearchBooking("id3", "Charlie Tag", "anna", "confirmed", 48, "2030-01-01", 520, 3),
)
BY_ID = {booking.id: booking for booking in SET}


def ids(viewer, params):
    return [booking.id for booking in found(SET, viewer, params)]


@pytest.mark.parametrize(
    ("viewer", "params", "expected"),
    [
        ("admin", {}, ["id3", "id2", "id1", "id0"]),  # по умолчанию -createdAt
        ("anna", {}, ["id3", "id2", "id0"]),  # BR-08: только свои
        ("mark", {}, ["id1"]),
        ("admin", {"name": "tAG"}, ["id3", "id2", "id1", "id0"]),
        ("admin", {"name": "жУКОВ"}, ["id2"]),
        ("admin", {"name": "Tag.Q"}, ["id1"]),  # точка буквально: не находит TagxQ
        ("admin", {"name": "nobody"}, []),
        ("admin", {"status": "confirmed"}, ["id3", "id1"]),
        ("admin", {"roomNumber": "7"}, ["id1", "id0"]),
        ("admin", {"checkInFrom": "2030-01-04"}, ["id2", "id0"]),  # граница включена
        ("admin", {"checkInTo": "2030-01-04"}, ["id3", "id2", "id1"]),
        ("anna", {"roomNumber": 7, "status": "pending"}, ["id0"]),
        ("admin", {"sort": "checkIn"}, ["id3", "id1", "id2", "id0"]),
        ("admin", {"sort": "-totalPrice"}, ["id3", "id0", "id2", "id1"]),
        ("admin", {"sort": "totalPrice"}, ["id1", "id2", "id0", "id3"]),  # 80 — число, не строка
        ("admin", {"sort": "name"}, ["id1", "id0", "id3", "id2"]),
        ("admin", {"sort": "createdAt"}, ["id0", "id1", "id2", "id3"]),
    ],
)
def test_found(viewer, params, expected):
    assert ids(viewer, params) == expected


def test_page_window_and_counts():
    page = expected_page(SET, "admin", {"sort": "createdAt", "limit": "3", "page": "2"})
    assert (page.ids, page.total, page.total_pages, page.page, page.limit) == (("id3",), 4, 2, 2, 3)


def test_defaults_and_empty_result():
    assert expected_page(SET, "admin", {}).page == 1
    assert expected_page(SET, "admin", {}).limit == 10
    empty = expected_page(SET, "admin", {"name": "nobody"})
    assert (empty.ids, empty.total, empty.total_pages) == ((), 0, None)  # totalPages не проверяем


def body(items_ids, total=None, total_pages=1, page=1, limit=10):
    items = [{"id": booking_id, "name": BY_ID[booking_id].name} for booking_id in items_ids]
    total = len(items) if total is None else total
    return {"items": items, "page": page, "limit": limit, "total": total, "totalPages": total_pages}


def test_correct_answer_has_no_problems():
    expected = expected_page(SET, "admin", {"status": "confirmed"})
    assert page_problems(expected, body(["id3", "id1"]), BY_ID) == ""


def test_wrong_filter_is_caught():
    """Сервер отдал pending вместе с confirmed."""
    expected = expected_page(SET, "admin", {"status": "confirmed"})
    problems = page_problems(expected, body(["id3", "id1", "id0"]), BY_ID)
    assert "items differ" in problems and "id0 Bravo Tag" in problems
    assert "total: expected 2, got 3" in problems


def test_wrong_order_is_caught():
    expected = expected_page(SET, "admin", {"sort": "totalPrice"})
    problems = page_problems(expected, body(["id3", "id0", "id2", "id1"]), BY_ID)
    assert "items differ" in problems and "total" not in problems


def test_lost_booking_is_caught():
    """Бронь пропала со страницы, total верный."""
    expected = expected_page(SET, "admin", {})
    problems = page_problems(expected, body(["id3", "id2", "id0"], total=4), BY_ID)
    assert "expected (4)" in problems and "got (3)" in problems and "id1 Alpha Tag.Q" in problems


def test_foreign_item_is_named():
    expected = expected_page(SET, "anna", {})
    got = body(["id3", "id2", "id0"])
    got["items"].append({"id": "zzz", "name": "Stranger"})
    got["total"] = 4
    assert "'Stranger' (not in the test set)" in page_problems(expected, got, BY_ID)
