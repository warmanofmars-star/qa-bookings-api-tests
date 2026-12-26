"""§6: поиск GET /api/bookings — фильтры, сортировка, страницы; BR-08 в pairwise.

Набор из 11 броней с уникальной меткой в name создаётся один раз на модуль
(data/search_set.py) и только читается. Ожидаемый ответ считает модель
utils/search_model.py по созданным броням, а не по ответам сервера.

Успешные ответы читаются клиентом без проверки контракта: контракт списка
охраняют test_contract.py и test_access_matrix.py, а дефект #13 (нет createdAt)
не должен ронять тесты поведения. Ошибки 400 — через assert_error.
"""

import time
import uuid
from dataclasses import dataclass
from datetime import date

import pytest

from api.auth_api import AuthApi
from api.bookings_api import BookingsApi, CreatedIds
from config import ADMIN, BASE_URL, OTHER_USER, USER
from data.builders import (
    booking_payload_at,
    reserve_window,
    rooms_slot,
    shift_date,
    window_period,
)
from data.rooms import expected_price
from data.search_pairwise import read_table, row_params
from data.search_set import FROM_INDEX, PLAN, ROOM, TO_INDEX, booking_name
from utils.assertions import assert_error
from utils.contract import describe_response
from utils.search_model import SearchBooking, expected_page, found, page_problems

pytestmark = pytest.mark.br("§6")

ACCOUNTS = {"anna": USER, "mark": OTHER_USER, "admin": ADMIN}


def login(credentials):
    response = AuthApi(BASE_URL, check_contract=False).login(credentials)
    assert response.status_code == 200, response.text
    return response.json()["accessToken"]


@pytest.fixture(scope="module")
def tokens():
    return {who: login(credentials) for who, credentials in ACCOUNTS.items()}


@pytest.fixture(scope="module")
def readers(tokens):
    """Клиенты для чтения списка: без проверки контракта (см. докстринг модуля)."""
    return {
        who: BookingsApi(BASE_URL, token, check_contract=False) for who, token in tokens.items()
    }


@dataclass(frozen=True)
class SearchSet:
    tag: str
    bookings: tuple  # SearchBooking в порядке создания
    by_id: dict

    def check_in(self, index):
        return self.bookings[index].check_in


def create_set(tokens, registry):
    """Создаёт брони плана; id попадают в registry сразу при 201."""
    clients = {
        who: BookingsApi(BASE_URL, token, check_contract=False, created_ids=registry)
        for who, token in tokens.items()
    }
    tag = f"Srch{uuid.uuid4().hex[:10]}"
    window_start, _ = rooms_slot(sorted({planned.room for planned in PLAN}), nights=1)
    window_start = date.fromisoformat(window_start)
    bookings = []
    for created, planned in enumerate(PLAN):
        check_in, check_out = window_period(window_start, planned.day, planned.day + planned.nights)
        payload = {
            **booking_payload_at(planned.room, check_in, check_out),
            "name": booking_name(planned, tag),
        }
        response = clients[planned.owner].create(payload)
        assert response.status_code == 201, f"Cannot create the search set: {response.text}"
        booking_id = response.json()["id"]
        # confirmed ставит admin, cancelled — владелец (как booking_in_status).
        setter = {"confirmed": "admin", "cancelled": planned.owner}.get(planned.status)
        if setter:
            response = clients[setter].change_status(booking_id, planned.status)
            assert response.status_code == 200, f"Cannot set {planned.status}: {response.text}"
        bookings.append(
            SearchBooking(
                id=booking_id,
                name=payload["name"],
                owner=planned.owner,
                status=planned.status,
                room_number=planned.room,
                check_in=check_in,
                total_price=expected_price(planned.room, planned.nights),
                created=created,
            )
        )
        # createdAt с точностью до мс: пауза, чтобы порядок создания был строгим.
        time.sleep(0.01)
    return SearchSet(tag, tuple(bookings), {booking.id: booking for booking in bookings})


@pytest.fixture(scope="module")
def search_set(tokens):
    """Набор на модуль; уборка от имени admin — и при падении подготовки."""
    registry = CreatedIds()
    cleanup = BookingsApi(BASE_URL, tokens["admin"], check_contract=False)
    try:
        yield create_set(tokens, registry)
    finally:
        not_deleted = []
        for booking_id in registry:
            response = cleanup.delete(booking_id)
            if response.status_code != 204:
                not_deleted.append(f"{booking_id}: {response.status_code} {response.text}")
        assert not not_deleted, f"Cleanup failed: {not_deleted}"


def check_search(readers, search_set, viewer, params, expected=None):
    """Запрос от имени viewer и сравнение с моделью; возвращает тело ответа."""
    expected = expected or expected_page(search_set.bookings, viewer, params)
    response = readers[viewer].list(**params)
    assert response.status_code == 200, f"Expected status 200.\n{describe_response(response)}"
    body = response.json()
    problems = page_problems(expected, body, search_set.by_id)
    assert not problems, (
        f"Search result differs from the model (viewer {viewer}, params {params}):\n"
        f"{problems}\n{describe_response(response)}"
    )
    return body


def first_names(bookings):
    return [booking.name.split()[0] for booking in bookings]


# --- Фильтры по одному, внутри набора ---------------------------------------------------

# (id, строка поиска по метке, первые имена найденных броней — проверка самой модели)
NAME_CASES = [
    ("tag", lambda tag: tag, [p.first_name for p in PLAN]),
    ("tag-other-case", lambda tag: tag.swapcase(), [p.first_name for p in PLAN]),
    ("part-across-words", lambda tag: f"RAVO {tag[:8]}".swapcase(), ["Bravo"]),
    ("cyrillic-other-case", lambda tag: f"{'Жуков'.swapcase()} {tag}", ["Жуков"]),
    # Спецсимволы — буквально: «.Q» не находит «xQ», «*Q» не находит «Q».
    ("dot", lambda tag: f"{tag}.Q", ["Bravo"]),
    ("asterisk", lambda tag: f"{tag}*Q", ["Delta"]),
    ("parenthesis", lambda tag: f"{tag}(Q", ["Hotel"]),
    ("nothing-found", lambda tag: f"{tag}-nobody", []),
]


@pytest.mark.parametrize(
    ("needle", "expected_names"),
    [case[1:] for case in NAME_CASES],
    ids=[case[0] for case in NAME_CASES],
)
def test_name_filter(readers, search_set, needle, expected_names):
    params = {"name": needle(search_set.tag), "limit": 100}
    model = found(search_set.bookings, "admin", params)
    assert sorted(first_names(model)) == sorted(expected_names), "Search set or model is wrong"

    body = check_search(readers, search_set, "admin", params)
    if not expected_names:
        assert body["items"] == [] and body["total"] == 0, body


@pytest.mark.parametrize("status", ["pending", "confirmed", "cancelled"])
def test_status_filter(readers, search_set, status):
    check_search(readers, search_set, "admin", {"name": search_set.tag, "status": status})


@pytest.mark.parametrize("room", [ROOM, 48])
def test_room_number_filter(readers, search_set, room):
    check_search(readers, search_set, "admin", {"name": search_set.tag, "roomNumber": room})


# Граница включена: день до и сама граница — бронь на границе найдена, день после — нет.
@pytest.mark.parametrize("shift", [-1, 0, 1], ids=["day-before", "boundary", "day-after"])
@pytest.mark.parametrize(("field", "index"), [("checkInFrom", FROM_INDEX), ("checkInTo", TO_INDEX)])
def test_check_in_filter(readers, search_set, field, index, shift):
    value = shift_date(search_set.check_in(index), shift)
    params = {"name": search_set.tag, field: value, "limit": 100}
    boundary_id = search_set.bookings[index].id
    included = boundary_id in [b.id for b in found(search_set.bookings, "admin", params)]
    assert included == ((shift <= 0) if field == "checkInFrom" else (shift >= 0)), "Model is wrong"
    check_search(readers, search_set, "admin", params)


def test_room_number_filter_finds_moved_booking(user_bookings_api, readback_api):
    """Бронь, перенесённую через PATCH roomNumber, находит фильтр по новому номеру."""
    start, (room, other_room) = reserve_window(rooms=2)
    payload = booking_payload_at(room, *window_period(start, 0, 2))
    created = user_bookings_api.create(payload)
    assert created.status_code == 201, f"Cannot prepare a booking: {created.text}"
    booking_id = created.json()["id"]
    moved = user_bookings_api.update(booking_id, {"roomNumber": other_room})
    assert moved.status_code == 200, f"Cannot move the booking: {moved.text}"

    def search(**params):
        response = readback_api.list(name=payload["name"], **params)
        assert response.status_code == 200, describe_response(response)
        return [(item["id"], item["roomNumber"]) for item in response.json()["items"]]

    # Контроль: без фильтра по номеру бронь находится, и номер у неё уже новый.
    assert search() == [(booking_id, other_room)]
    by_room = search(roomNumber=other_room)
    assert by_room == [(booking_id, other_room)], (
        f"Booking {booking_id} moved to room {other_room} by PATCH: "
        f"filter roomNumber={other_room} found {len(by_room)} booking(s) {by_room}"
    )
    assert search(roomNumber=room) == [], f"Booking {booking_id} is still found in room {room}"


# --- Фильтры без метки: вся база, все страницы ---------------------------------------------


def all_items(api, params):
    """Все страницы по 100: элементы без повторов, total одинаков на всех страницах."""
    pages = []
    page, total_pages = 1, 1
    while page <= total_pages:
        response = api.list(**params, limit=100, page=page)
        assert response.status_code == 200, describe_response(response)
        body = response.json()
        if page == 1:
            total, total_pages = body["total"], body["totalPages"]
            assert total_pages <= 1000, f"Too many pages: {total_pages}"
        assert body["total"] == total, f"total changed on page {page}: {body['total']} != {total}"
        pages.append(body["items"])
        page += 1
    items = [item for chunk in pages for item in chunk]
    ids = [item["id"] for item in items]
    repeated = sorted({booking_id for booking_id in ids if ids.count(booking_id) > 1})
    assert not repeated, f"Bookings repeated across pages {params}: {repeated}"
    assert len(items) == total, f"total {total}, but pages hold {len(items)} items {params}"
    return items


UNTAGGED_CASES = [
    ("status-pending", lambda s: {"status": "pending"}, lambda i, v: i["status"] == v),
    ("status-confirmed", lambda s: {"status": "confirmed"}, lambda i, v: i["status"] == v),
    ("status-cancelled", lambda s: {"status": "cancelled"}, lambda i, v: i["status"] == v),
    ("roomNumber", lambda s: {"roomNumber": ROOM}, lambda i, v: i["roomNumber"] == v),
    (
        "checkInFrom",
        lambda s: {"checkInFrom": s.check_in(FROM_INDEX)},
        lambda i, v: i["checkIn"] >= v,
    ),
    ("checkInTo", lambda s: {"checkInTo": s.check_in(TO_INDEX)}, lambda i, v: i["checkIn"] <= v),
]


@pytest.mark.parametrize(
    ("make_params", "fits"),
    [case[1:] for case in UNTAGGED_CASES],
    ids=[case[0] for case in UNTAGGED_CASES],
)
def test_filter_over_whole_database(readers, search_set, make_params, fits):
    params = make_params(search_set)
    (value,) = params.values()
    items = all_items(readers["admin"], params)

    wrong = [f"{i['id']} {i['name']!r}: {i}" for i in items if not fits(i, value)]
    assert not wrong, f"Items do not match {params}:\n" + "\n".join(wrong)
    ids = {item["id"] for item in items}
    expected = found(search_set.bookings, "admin", params)
    lost = [f"{b.id} {b.name}" for b in expected if b.id not in ids]
    assert not lost, f"Matching bookings of the test set are not found by {params}: {lost}"


# --- Сортировка ----------------------------------------------------------------------------

SORTS = [
    "checkIn",
    "-checkIn",
    "createdAt",
    "-createdAt",
    "totalPrice",
    "-totalPrice",
    "name",
    "-name",
]


@pytest.mark.parametrize("sort", [None, *SORTS], ids=["default", *SORTS])
def test_sort(readers, search_set, sort):
    """Без sort — как -createdAt (модель подставляет значение по умолчанию)."""
    params = {"name": search_set.tag, "limit": 100}
    if sort:
        params["sort"] = sort
    check_search(readers, search_set, "admin", params)


# --- Страницы ------------------------------------------------------------------------------


def test_default_page_and_limit(readers, search_set):
    """Без page и limit: страница 1, limit 10 — 10 из 11 броней набора, страниц 2."""
    body = check_search(readers, search_set, "admin", {"name": search_set.tag})
    assert (body["page"], body["limit"], len(body["items"])) == (1, 10, 10), body


@pytest.mark.parametrize("limit", [1, 3, 10, 11, 100])
def test_total_pages_is_rounded_up(readers, search_set, limit):
    """totalPages = ⌈total / limit⌉, page и limit — как в запросе."""
    check_search(readers, search_set, "admin", {"name": search_set.tag, "limit": limit})


def test_limit_one_last_page(readers, search_set):
    params = {"name": search_set.tag, "limit": 1, "page": len(PLAN)}
    body = check_search(readers, search_set, "admin", params)
    assert len(body["items"]) == 1, body


@pytest.mark.parametrize("sort", [None, "name"], ids=["default", "name"])
def test_walk_all_pages(readers, search_set, sort):
    """limit меньше набора: все страницы вместе — весь набор без потерь и повторов
    в общем порядке; последняя страница неполная; total одинаков на каждой странице."""
    params = {"name": search_set.tag, "limit": 3}
    if sort:
        params["sort"] = sort
    model = found(search_set.bookings, "admin", params)
    pages = -(-len(model) // 3)
    assert len(model) % 3, "The last page must be incomplete: change the set size"

    walked = []
    for page in range(1, pages + 1):
        body = check_search(readers, search_set, "admin", {**params, "page": page})
        walked += [item["id"] for item in body["items"]]
    assert walked == [booking.id for booking in model], "Pages together differ from the model"


# --- Неверные параметры --------------------------------------------------------------------

INVALID = [
    ("page", "0"),
    ("page", "-1"),
    ("page", "abc"),
    ("limit", "0"),
    ("limit", "101"),
    ("limit", "abc"),
    ("sort", "price"),
    ("status", "archived"),
    ("roomNumber", "0"),
    ("roomNumber", "51"),
    ("roomNumber", "abc"),
    ("checkInFrom", "2030-02-30"),
    ("checkInFrom", "01.02.2030"),
    ("checkInTo", "2030-02-30"),
    ("checkInTo", "01.02.2030"),
]


@pytest.mark.parametrize(("field", "value"), INVALID, ids=[f"{f}={v}" for f, v in INVALID])
def test_invalid_parameter_is_rejected(tokens, field, value):
    api = BookingsApi(BASE_URL, tokens["admin"])  # 400 проверяется и по контракту
    response = api.list(**{field: value})
    assert_error(response, 400, "VALIDATION_ERROR", [field])


# --- Pairwise ------------------------------------------------------------------------------

PAIRWISE = read_table()


@pytest.mark.br("BR-08")
@pytest.mark.parametrize(
    "row", PAIRWISE, ids=[f"{n:02d}-" + "-".join(row.values()) for n, row in enumerate(PAIRWISE, 1)]
)
def test_search_pairwise(readers, search_set, row):
    params = row_params(row, search_set.tag, search_set.bookings)
    check_search(readers, search_set, row["viewer"], params)
