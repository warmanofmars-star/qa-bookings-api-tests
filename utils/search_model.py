"""Модель поиска GET /api/bookings (REQUIREMENTS §6, BR-08): ожидаемая страница
по броням, которые создал сам тест.

Сервер с самим собой не сравниваем: фильтры, сортировку и страницу считает
эта модель по известным тесту значениям (имя, статус, номер, даты, цена по §3).
Порядок создания — номер created, а не поле createdAt: на 3.1.0-rc его
в списке нет (#13), сравниваются id.
"""

import math
from dataclasses import dataclass

DEFAULT_SORT = "-createdAt"  # §6: сортировка по умолчанию
DEFAULT_PAGE = 1
DEFAULT_LIMIT = 10  # §6: limit по умолчанию


@dataclass(frozen=True)
class SearchBooking:
    """Бронь набора глазами теста: что отправили и что задаёт спецификация."""

    id: str
    name: str
    owner: str  # anna / mark
    status: str
    room_number: int
    check_in: str  # ISO: строки сравниваются как даты
    total_price: int  # BR-05 по таблице §3, а не из ответа
    created: int  # порядковый номер создания


# Значения полей сортировки уникальны в наборе: порядок равных спека не задаёт.
SORT_KEYS = {
    "checkIn": lambda booking: booking.check_in,
    "createdAt": lambda booking: booking.created,
    "totalPrice": lambda booking: booking.total_price,
    "name": lambda booking: booking.name,
}


@dataclass(frozen=True)
class ExpectedPage:
    ids: tuple
    total: int
    total_pages: int | None  # None — не проверяем: при total 0 спека молчит
    page: int
    limit: int


def visible_to(booking, viewer):
    """BR-08: admin видит все брони, user — только свои."""
    return viewer == "admin" or booking.owner == viewer


def matches(booking, params):
    """Фильтры §6, объединённые через И; отсутствующий фильтр не ограничивает."""
    name = params.get("name")
    if name is not None and name.lower() not in booking.name.lower():
        return False  # часть имени, без учёта регистра, буквально
    if "status" in params and booking.status != params["status"]:
        return False
    if "roomNumber" in params and booking.room_number != int(params["roomNumber"]):
        return False
    if "checkInFrom" in params and booking.check_in < params["checkInFrom"]:
        return False  # checkIn >= checkInFrom
    if "checkInTo" in params and booking.check_in > params["checkInTo"]:
        return False  # checkIn <= checkInTo
    return True


def found(bookings, viewer, params):
    """Все подходящие брони в порядке sort (без разбиения на страницы)."""
    sort = params.get("sort", DEFAULT_SORT)
    key = SORT_KEYS[sort.removeprefix("-")]
    chosen = [b for b in bookings if visible_to(b, viewer) and matches(b, params)]
    return sorted(chosen, key=key, reverse=sort.startswith("-"))


def expected_page(bookings, viewer, params):
    """Ожидаемая страница: items, total, totalPages, page, limit."""
    items = found(bookings, viewer, params)
    page = int(params.get("page", DEFAULT_PAGE))
    limit = int(params.get("limit", DEFAULT_LIMIT))
    total = len(items)
    window = items[(page - 1) * limit : page * limit]
    return ExpectedPage(
        ids=tuple(booking.id for booking in window),
        total=total,
        total_pages=math.ceil(total / limit) if total else None,
        page=page,
        limit=limit,
    )


def _listed(ids, names):
    if not ids:
        return "  (none)"
    lines = (f"  {n}. {booking_id} {names(booking_id)}" for n, booking_id in enumerate(ids, 1))
    return "\n".join(lines)


def page_problems(expected, body, by_id):
    """Расхождения ответа с моделью: текст для сообщения или пустая строка.

    by_id — брони набора по id: в сообщении у каждого id есть имя.
    """
    got_ids = [item["id"] for item in body["items"]]
    got_names = {item["id"]: item.get("name") for item in body["items"]}

    def names(booking_id):
        if booking_id in by_id:
            return by_id[booking_id].name
        return f"{got_names.get(booking_id)!r} (not in the test set)"

    problems = []
    if got_ids != list(expected.ids):
        problems.append(
            f"items differ:\nexpected ({len(expected.ids)}):\n{_listed(expected.ids, names)}"
            f"\ngot ({len(got_ids)}):\n{_listed(got_ids, names)}"
        )
    for field, value in (
        ("total", expected.total),
        ("totalPages", expected.total_pages),
        ("page", expected.page),
        ("limit", expected.limit),
    ):
        if value is not None and body.get(field) != value:
            problems.append(f"{field}: expected {value}, got {body.get(field)!r}")
    return "\n".join(problems)
