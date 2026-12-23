"""GET /api/rooms/availability — §3, BR-02, BR-03, BR-04, BR-05, BR-11.

Ответ сверяется с таблицей §3 (data/rooms.py). Другие брони в базе могут занять
часть номеров на любой период, поэтому полнота фильтра проверяется сравнением
с выдачей без фильтра на тот же период, а не с числом 50. Номера, которые тест
бронирует сам, берутся из сетки слотов (data/builders.py): на эти даты в них
ничего больше нет. Скрытие занятого номера без фильтров (pending) и полуоткрытые
периоды — в test_booking_overlap.py.
"""

import calendar
from datetime import date, timedelta

import pytest

from data.builders import booking_payload_at, category_rooms_slot, reserve_window, window_period
from data.rooms import ALL_ROOMS, CATEGORIES, expected_price, room_fields, rooms_matching
from utils.assertions import assert_error
from utils.contract import describe_response

pytestmark = pytest.mark.br("BR-04")

MAX_SHOWN = 10  # строк о проблемах ответа в сообщении; остальные — числом


def availability_problems(body, check_in, check_out, nights):
    """Всё, что в ответе не так: эхо периода, total, повторы, поля §3, totalPrice."""
    problems = []
    echo = {key: body.get(key) for key in ("checkIn", "checkOut", "nights")}
    expected_echo = {"checkIn": check_in, "checkOut": check_out, "nights": nights}
    if echo != expected_echo:
        problems.append(f"period: expected {expected_echo}, got {echo}")
    items = body.get("items", [])
    if body.get("total") != len(items):
        problems.append(f"total {body.get('total')} != {len(items)} items")
    numbers = [room["number"] for room in items]
    repeated = sorted({number for number in numbers if numbers.count(number) > 1})
    if repeated:
        problems.append(f"repeated rooms: {repeated}")
    for room in items:
        number = room["number"]
        if number not in ALL_ROOMS:
            problems.append(f"room {number} does not exist (§3: 1…50)")
            continue
        actual = {field: room.get(field) for field in ("category", "capacity", "pricePerNight")}
        if actual != room_fields(number):
            problems.append(f"room {number}: expected {room_fields(number)}, got {actual}")
        price = expected_price(number, nights)
        if room.get("totalPrice") != price:
            problems.append(
                f"room {number}: totalPrice {room.get('totalPrice')!r}, expected {price} "
                f"({nights} nights × {room_fields(number)['pricePerNight']})"
            )
    return problems


def available(rooms_api, check_in, check_out, nights, **filters):
    """Номера из ответа 200 (множество); любая ошибка ответа — падение со списком."""
    response = rooms_api.availability(checkIn=check_in, checkOut=check_out, **filters)
    where = describe_response(response)
    assert response.status_code == 200, where
    problems = availability_problems(response.json(), check_in, check_out, nights)
    shown = problems[:MAX_SHOWN] + [f"… and {len(problems) - MAX_SHOWN} more"] * (
        len(problems) > MAX_SHOWN
    )
    assert not problems, (
        f"Availability is wrong ({len(problems)} problem(s)):\n  "
        + "\n  ".join(shown)
        + f"\n{where}"
    )
    return {room["number"] for room in response.json()["items"]}


# --- Период и цена ---------------------------------------------------------------------


@pytest.mark.br("BR-05")
@pytest.mark.parametrize("nights", [1, 3, 30])
def test_availability_prices_whole_period(rooms_api, nights):
    """totalPrice каждого номера = nights × цена §3; свой свободный номер в выдаче есть."""
    start, (room,) = reserve_window()
    check_in, check_out = window_period(start, 0, nights)

    numbers = available(rooms_api, check_in, check_out, nights)

    assert room in numbers, f"Free room {room} is missing: {sorted(numbers)}"


# --- Фильтры guests и category ---------------------------------------------------------

FILTERS = [
    *(pytest.param(guests, None, id=f"guests-{guests}") for guests in (1, 2, 3, 4)),
    *(pytest.param(None, category, id=category) for category in CATEGORIES),
    # guests + category: в том числе больше вместимости категории — пустой результат.
    *(
        pytest.param(guests, category, id=f"{category}-guests-{guests}")
        for category in CATEGORIES
        for guests in (1, 2, 3, 4)
    ),
]


@pytest.mark.br("BR-03")
@pytest.mark.parametrize("guests, category", FILTERS)
def test_availability_filters(rooms_api, guests, category):
    """С фильтром — ровно те номера выдачи без фильтра, что подходят по §3."""
    start, _ = reserve_window()
    check_in, check_out = window_period(start, 0, 3)
    filters = {"guests": guests, "category": category}
    filters = {key: value for key, value in filters.items() if value is not None}

    everything = available(rooms_api, check_in, check_out, 3)
    filtered = available(rooms_api, check_in, check_out, 3, **filters)

    expected = everything & set(rooms_matching(category=category, min_capacity=guests))
    assert filtered == expected, (
        f"Filter {filters}: missing {sorted(expected - filtered)}, "
        f"unexpected {sorted(filtered - expected)}"
    )


# --- Занятый номер ---------------------------------------------------------------------


def test_availability_hides_confirmed_room(booking_in_status, rooms_api):
    """Подтверждённая бронь занимает номер так же, как pending (BR-04, активные статусы)."""
    start, (room, other_room) = reserve_window(rooms=2)
    check_in, check_out = window_period(start, 10, 15)
    booking_in_status("confirmed", booking_payload_at(room, check_in, check_out))

    numbers = available(rooms_api, check_in, check_out, 5)

    assert room not in numbers, f"Booked room {room} is shown: {sorted(numbers)}"
    assert other_room in numbers, f"Free room {other_room} is missing: {sorted(numbers)}"


@pytest.mark.parametrize("category", CATEGORIES)
@pytest.mark.parametrize("status", ["pending", "confirmed"])
def test_availability_filters_hide_booked_room(booking_in_status, rooms_api, status, category):
    """Занятый номер не появляется ни с одним фильтром; свободный той же категории — есть."""
    (room, other_room), check_in, check_out = category_rooms_slot(category)
    booking_in_status(status, booking_payload_at(room, check_in, check_out))
    capacity = CATEGORIES[category].capacity

    problems = []
    for filters in (
        {"guests": capacity},
        {"category": category},
        {"guests": capacity, "category": category},
    ):
        numbers = available(rooms_api, check_in, check_out, 2, **filters)
        if room in numbers:
            problems.append(f"{filters}: booked room {room} is shown")
        if other_room not in numbers:
            problems.append(f"{filters}: free room {other_room} is missing")
    assert not problems, f"{status} booking in room {room}:\n  " + "\n  ".join(problems)


# --- Неверные параметры → 400 ----------------------------------------------------------


def common_year(year):
    """Первый невисокосный год, начиная с year."""
    while calendar.isleap(year):
        year += 1
    return year


@pytest.fixture
def far_period(server_today):
    """Правильный период далеко в будущем: (checkIn, checkOut) как date."""
    check_in = server_today + timedelta(days=1500)
    return check_in, check_in + timedelta(days=2)


def assert_rejected(rooms_api, params, fields=None):
    """400 VALIDATION_ERROR (BR-11); fields — поля, которые должны быть в details."""
    assert_error(rooms_api.availability(**params), 400, "VALIDATION_ERROR", fields=fields)


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("missing", ["checkIn", "checkOut"])
def test_availability_without_date_is_rejected(rooms_api, far_period, missing):
    params = {"checkIn": far_period[0].isoformat(), "checkOut": far_period[1].isoformat()}
    del params[missing]
    assert_rejected(rooms_api, params, [missing])


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("days", [0, -2], ids=["same-day", "before-checkIn"])
def test_availability_check_out_not_after_check_in_is_rejected(rooms_api, far_period, days):
    check_in = far_period[0]
    params = {"checkIn": check_in.isoformat(), "checkOut": (check_in + timedelta(days)).isoformat()}
    # BR-11 в REQUIREMENTS.md называет для этого правила поле checkOut.
    assert_rejected(rooms_api, params, ["checkOut"])


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
def test_availability_of_31_nights_is_rejected(rooms_api, far_period):
    check_in = far_period[0]
    params = {"checkIn": check_in.isoformat(), "checkOut": (check_in + timedelta(31)).isoformat()}
    # Поле не проверяем: вопрос 8 в docs/COVERAGE.md.
    assert_rejected(rooms_api, params)


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("field", ["checkIn", "checkOut"])
@pytest.mark.parametrize("impossible", ["02-30", "02-29"], ids=["feb30", "feb29-common-year"])
def test_availability_impossible_date_is_rejected(rooms_api, server_today, field, impossible):
    year = common_year(server_today.year + 5)
    if field == "checkIn":
        params = {"checkIn": f"{year}-{impossible}", "checkOut": f"{year}-03-03"}
    else:
        params = {"checkIn": f"{year}-02-27", "checkOut": f"{year}-{impossible}"}
    assert_rejected(rooms_api, params, [field])


# Чужой формат той же правильной даты; однозначные месяц и день — для «без нулей».
WRONG_FORMATS = {
    "dd.mm.yyyy": lambda day: day.strftime("%d.%m.%Y"),
    "yyyy/mm/dd": lambda day: day.strftime("%Y/%m/%d"),
    "no-leading-zeros": lambda day: f"{day.year}-{day.month}-{day.day}",
    "with-time": lambda day: f"{day.isoformat()}T00:00:00Z",
}


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("kind", WRONG_FORMATS)
@pytest.mark.parametrize("field", ["checkIn", "checkOut"])
def test_availability_wrong_date_format_is_rejected(rooms_api, server_today, field, kind):
    year = server_today.year + 5
    dates = {"checkIn": date(year, 6, 1), "checkOut": date(year, 6, 3)}
    params = {name: day.isoformat() for name, day in dates.items()}
    params[field] = WRONG_FORMATS[kind](dates[field])
    assert_rejected(rooms_api, params, [field])


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
def test_availability_check_in_yesterday_is_rejected(rooms_api, server_today):
    """«Вчера» — по дате сервера today из GET /api/info (UTC)."""
    params = {
        "checkIn": (server_today - timedelta(days=1)).isoformat(),
        "checkOut": (server_today + timedelta(days=1)).isoformat(),
    }
    assert_rejected(rooms_api, params, ["checkIn"])


@pytest.mark.br("BR-03")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "field, value",
    [
        pytest.param("guests", 0, id="guests-0"),
        pytest.param("guests", 5, id="guests-5"),
        pytest.param("guests", "abc", id="guests-abc"),
        pytest.param("category", "lux", id="category-unknown"),
    ],
)
def test_availability_invalid_filter_is_rejected(rooms_api, far_period, field, value):
    params = {"checkIn": far_period[0].isoformat(), "checkOut": far_period[1].isoformat()}
    assert_rejected(rooms_api, {**params, field: value}, [field])
