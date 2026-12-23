"""Валидация полей при создании брони (POST): BR-01, BR-02, BR-03, §4.

Отказ — 400 VALIDATION_ERROR в формате BR-11; поле в details проверяем, только
если спека однозначно называет поле. Принятые и отвергнутые значения — в разных
функциях: функция отказов целиком может стоять в реестре известных дефектов.

Даты — из сетки слотов (data/builders.py, далеко в будущем). Даты рядом с
сегодня и 29 февраля — в номере, свободном по GET /api/rooms/availability.
«Сегодня» — дата сервера из GET /api/info.
"""

import calendar
import uuid
from datetime import date, timedelta

import pytest

from data.builders import booking_payload, booking_payload_at, category_slot, next_slot
from data.rooms import CATEGORIES
from utils.assertions import assert_error

REQUIRED_FIELDS = ["name", "email", "roomNumber", "checkIn", "checkOut", "guests"]


def assert_rejected(api, payload, fields=None):
    """400 VALIDATION_ERROR (BR-11); fields — поля, которые должны быть в details."""
    assert_error(api.create(payload), 400, "VALIDATION_ERROR", fields=fields)


def assert_created(api, payload):
    """201: бронь создана; возвращает тело ответа."""
    response = api.create(payload)
    assert response.status_code == 201, response.text
    return response.json()


def future_year():
    """Год заведомо в будущем: следующий за годом свободного слота."""
    _, check_in, _ = next_slot()
    return date.fromisoformat(check_in).year + 1


def common_year(year):
    """Первый невисокосный год, начиная с year."""
    while calendar.isleap(year):
        year += 1
    return year


def nearest_leap_day(earliest):
    """29 февраля ближайшего високосного года, не раньше earliest."""
    year = earliest.year
    while not (calendar.isleap(year) and date(year, 2, 29) >= earliest):
        year += 1
    return date(year, 2, 29)


# --- BR-01: номер ---------------------------------------------------------------------
# 0 и 51 — test_booking_validation.py, 1 и 50 приняты — test_booking_price.py.


@pytest.mark.br("BR-01")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "value",
    [
        pytest.param("12", id="string"),  # прямо в BR-01: строка — не целое
        pytest.param(12.5, id="fraction"),
        pytest.param(None, id="null"),
    ],
)
def test_room_number_of_wrong_type_is_rejected(user_bookings_api, value):
    payload = booking_payload()
    payload["roomNumber"] = value
    assert_rejected(user_bookings_api, payload, fields=["roomNumber"])


# --- BR-02: период --------------------------------------------------------------------


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
def test_check_out_before_check_in_is_rejected(user_bookings_api):
    payload = booking_payload()
    payload["checkIn"], payload["checkOut"] = payload["checkOut"], payload["checkIn"]
    # Пример wrongPeriod в openapi.yaml называет checkOut.
    assert_rejected(user_bookings_api, payload, fields=["checkOut"])


# Несуществующая дата в checkIn или checkOut; второе поле — правильная дата рядом.
@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("field", ["checkIn", "checkOut"])
@pytest.mark.parametrize(
    "impossible",
    [
        pytest.param(lambda year: f"{year}-02-30", id="feb30"),
        pytest.param(lambda year: f"{common_year(year)}-02-29", id="feb29-common-year"),
    ],
)
def test_impossible_date_is_rejected(user_bookings_api, field, impossible):
    year = common_year(future_year())
    room_number, *_ = next_slot()
    if field == "checkIn":
        check_in, check_out = impossible(year), f"{year}-03-03"
    else:
        check_in, check_out = f"{year}-02-27", impossible(year)
    payload = booking_payload_at(room_number, check_in, check_out)
    assert_rejected(user_bookings_api, payload, fields=[field])


# Неверный формат: дата 1 июня (checkIn) / 3 июня (checkOut) будущего года.
# Однозначные месяц и день нужны для случая без ведущих нулей.
WRONG_FORMATS = {
    "dd.mm.yyyy": lambda day: day.strftime("%d.%m.%Y"),
    "yyyy/mm/dd": lambda day: day.strftime("%Y/%m/%d"),
    "no-leading-zeros": lambda day: f"{day.year}-{day.month}-{day.day}",
    "with-time": lambda day: f"{day.isoformat()}T00:00:00Z",
    "empty": lambda day: "",
    "number": lambda day: int(day.strftime("%Y%m%d")),
    "null": lambda day: None,
}
# checkIn — все форматы; checkOut — те же правила, достаточно самых коварных.
FORMAT_CASES = [
    *(pytest.param("checkIn", kind, id=f"checkIn-{kind}") for kind in WRONG_FORMATS),
    *(
        pytest.param("checkOut", kind, id=f"checkOut-{kind}")
        for kind in ("no-leading-zeros", "with-time", "null")
    ),
]


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("field, kind", FORMAT_CASES)
def test_wrong_date_format_is_rejected(user_bookings_api, field, kind):
    year = future_year()
    room_number, *_ = next_slot()
    dates = {"checkIn": date(year, 6, 1), "checkOut": date(year, 6, 3)}
    payload = booking_payload_at(
        room_number, dates["checkIn"].isoformat(), dates["checkOut"].isoformat()
    )
    payload[field] = WRONG_FORMATS[kind](dates[field])
    assert_rejected(user_bookings_api, payload, fields=[field])


@pytest.mark.br("BR-02")
@pytest.mark.parametrize("field", ["checkIn", "checkOut"])
def test_leap_day_is_accepted(user_bookings_api, free_room, server_today, field):
    if field == "checkIn":
        leap_day = nearest_leap_day(server_today)
        check_in, check_out = leap_day, leap_day + timedelta(days=1)
    else:
        # Заезд 28 февраля не должен оказаться в прошлом.
        leap_day = nearest_leap_day(server_today + timedelta(days=1))
        check_in, check_out = leap_day - timedelta(days=1), leap_day
    period = check_in.isoformat(), check_out.isoformat()
    payload = booking_payload_at(free_room(*period), *period)

    booking = assert_created(user_bookings_api, payload)

    assert (booking["checkIn"], booking["checkOut"], booking["nights"]) == (*period, 1), booking


@pytest.mark.br("BR-02")
@pytest.mark.br("BR-11")
def test_check_in_yesterday_is_rejected(user_bookings_api, free_room, server_today):
    yesterday = (server_today - timedelta(days=1)).isoformat()
    tomorrow = (server_today + timedelta(days=1)).isoformat()
    # Номер свободен с сегодня: прошлое availability не принимает.
    room_number = free_room(server_today.isoformat(), tomorrow)
    payload = booking_payload_at(room_number, yesterday, tomorrow)
    assert_rejected(user_bookings_api, payload, fields=["checkIn"])


@pytest.mark.br("BR-02")
def test_check_in_today_is_accepted(user_bookings_api, free_room, server_today):
    period = server_today.isoformat(), (server_today + timedelta(days=1)).isoformat()
    payload = booking_payload_at(free_room(*period), *period)

    booking = assert_created(user_bookings_api, payload)

    assert (booking["checkIn"], booking["nights"]) == (period[0], 1), booking


# --- BR-03: гости ---------------------------------------------------------------------


@pytest.mark.br("BR-03")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(0, id="zero"),
        pytest.param("2", id="string"),
        pytest.param(1.5, id="fraction"),
        pytest.param(None, id="null"),
    ],
)
def test_guests_of_wrong_value_is_rejected(user_bookings_api, value):
    payload = booking_payload()
    payload["guests"] = value
    assert_rejected(user_bookings_api, payload, fields=["guests"])


@pytest.mark.br("BR-03")
@pytest.mark.parametrize("category", CATEGORIES)
def test_guests_up_to_capacity_are_accepted(user_bookings_api, category):
    capacity = CATEGORIES[category].capacity
    payload = booking_payload_at(*category_slot(category))
    payload["guests"] = capacity

    booking = assert_created(user_bookings_api, payload)

    assert booking["guests"] == capacity, booking


@pytest.mark.br("BR-03")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("category", CATEGORIES)
def test_guests_over_capacity_are_rejected(user_bookings_api, category):
    payload = booking_payload_at(*category_slot(category))
    payload["guests"] = CATEGORIES[category].capacity + 1
    # Пример tooManyGuests в openapi.yaml называет guests.
    assert_rejected(user_bookings_api, payload, fields=["guests"])


# --- §4: name, email, notes, обязательные поля ----------------------------------------


def name_of_length(length):
    """Уникальное имя ровно из length символов (уникальная часть — в начале)."""
    return f"Autotest{uuid.uuid4().hex}"[:length].ljust(length, "x")


@pytest.mark.br("§4")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("length", [1, 101])
def test_name_of_wrong_length_is_rejected(user_bookings_api, length):
    payload = booking_payload()
    payload["name"] = name_of_length(length)
    assert_rejected(user_bookings_api, payload, fields=["name"])


@pytest.mark.br("§4")
@pytest.mark.parametrize("length", [2, 100])
def test_name_of_boundary_length_is_accepted(user_bookings_api, length):
    payload = booking_payload()
    payload["name"] = name_of_length(length)

    booking = assert_created(user_bookings_api, payload)

    assert booking["name"] == payload["name"], booking


@pytest.mark.br("§4")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "email",
    [
        pytest.param("autotest.autotest.qa", id="no-at"),
        pytest.param("@autotest.qa", id="no-local-part"),
        pytest.param("autotest@", id="no-domain"),
        pytest.param("auto test@autotest.qa", id="space"),
        pytest.param("autotest@@autotest.qa", id="two-at"),
    ],
)
def test_invalid_email_is_rejected(user_bookings_api, email):
    payload = booking_payload()
    payload["email"] = email
    assert_rejected(user_bookings_api, payload, fields=["email"])


@pytest.mark.br("§4")
def test_notes_of_max_length_are_accepted(user_bookings_api):
    payload = {**booking_payload(), "notes": "n" * 500}

    booking = assert_created(user_bookings_api, payload)

    assert booking["notes"] == payload["notes"], booking


@pytest.mark.br("§4")
@pytest.mark.br("BR-11")
def test_too_long_notes_are_rejected(user_bookings_api):
    payload = {**booking_payload(), "notes": "n" * 501}
    assert_rejected(user_bookings_api, payload, fields=["notes"])


@pytest.mark.br("§4")
def test_omitted_notes_become_empty(user_bookings_api, readback_api):
    payload = booking_payload()
    assert "notes" not in payload

    booking = assert_created(user_bookings_api, payload)

    assert booking["notes"] == "", booking
    stored = readback_api.get(booking["id"])
    assert stored.status_code == 200, stored.text
    assert stored.json()["notes"] == "", stored.text


@pytest.mark.br("§4")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_missing_required_field_is_rejected(user_bookings_api, field):
    payload = booking_payload()
    del payload[field]
    assert_rejected(user_bookings_api, payload, fields=[field])


@pytest.mark.br("§4")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "missing",
    [
        pytest.param(["email", "checkOut"], id="email-checkOut"),  # пример missingFields
        pytest.param(REQUIRED_FIELDS, id="all"),
    ],
)
def test_all_missing_fields_are_named(user_bookings_api, missing):
    payload = {k: v for k, v in booking_payload().items() if k not in missing}
    assert_rejected(user_bookings_api, payload, fields=missing)
