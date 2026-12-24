"""Валидация полей при изменении брони (PUT, PATCH): BR-01, BR-02, BR-03, §4.

PUT и PATCH проверяют те же правила, что и создание (openapi.yaml: «Same rules
as PUT», PUT — BR-01…BR-05). После отказа бронь не изменилась: read-back GET
от admin без проверки контракта — контракт GET охраняют свои тесты.

PATCH одного поля проверяется вместе с сохранёнными полями: поле само по себе
верно, а нарушение — в сочетании. Какое поле назвать в details, спека не
говорит — поле не проверяем.
"""

from datetime import timedelta

import pytest

from data.builders import (
    booking_payload,
    booking_payload_at,
    replace_payload,
    rooms_slot,
    shift_date,
)
from data.rooms import CATEGORIES, category_of
from utils.assertions import assert_error

REQUIRED_FIELDS = ["name", "email", "roomNumber", "checkIn", "checkOut", "guests"]
METHODS = [pytest.param("put", id="PUT"), pytest.param("patch", id="PATCH")]


def get_booking(readback_api, booking_id):
    """Текущая бронь для проверки результата; без проверки контракта GET."""
    response = readback_api.get(booking_id)
    assert response.status_code == 200, response.text
    return response.json()


def send(api, method, booking, changes):
    """PUT — полное тело из брони с заменой changes; PATCH — только changes."""
    if method == "put":
        return api.replace(booking["id"], replace_payload(booking, **changes))
    return api.update(booking["id"], changes)


def assert_unchanged(readback_api, before):
    """Бронь целиком та же, что до запроса (updatedAt тоже)."""
    assert get_booking(readback_api, before["id"]) == before


@pytest.fixture
def stored_booking(new_booking, readback_api):
    """Бронь anna (standard, 2 ночи, 1 гость) в виде, как её отдаёт GET."""
    return get_booking(readback_api, new_booking["id"])


# --- Неверное значение: PUT и PATCH ---------------------------------------------------


def yesterday_in_free_room(booking, today, free_room):
    """Заезд вчера, выезд завтра, в номере, свободном с сегодня."""
    tomorrow = (today + timedelta(days=1)).isoformat()
    return {
        "roomNumber": free_room(today.isoformat(), tomorrow),
        "checkIn": (today - timedelta(days=1)).isoformat(),
        "checkOut": tomorrow,
    }


def impossible_check_out(booking, today, free_room):
    """checkOut 30 февраля, checkIn 27 февраля следующего года после брони."""
    year = int(booking["checkIn"][:4]) + 1
    return {"checkIn": f"{year}-02-27", "checkOut": f"{year}-02-30"}


# (изменения из брони, сегодня и free_room; поля в details или None)
INVALID_CASES = [
    pytest.param(lambda b, today, free: {"roomNumber": 51}, ["roomNumber"], id="room-51"),
    pytest.param(
        lambda b, today, free: {"guests": category_of(b["roomNumber"]).capacity + 1},
        ["guests"],
        id="guests-over-capacity",
    ),
    pytest.param(
        lambda b, today, free: {"checkIn": shift_date(b["checkIn"], 1), "checkOut": b["checkIn"]},
        ["checkOut"],
        id="checkOut-before-checkIn",
    ),
    # 31 ночь: спека не говорит, какое поле назвать.
    pytest.param(
        lambda b, today, free: {"checkIn": b["checkIn"], "checkOut": shift_date(b["checkIn"], 31)},
        None,
        id="31-nights",
    ),
    pytest.param(impossible_check_out, ["checkOut"], id="impossible-date"),
    pytest.param(yesterday_in_free_room, ["checkIn"], id="checkIn-yesterday"),
]


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("make_changes, fields", INVALID_CASES)
@pytest.mark.parametrize("method", METHODS)
def test_invalid_change_is_rejected(
    user_bookings_api,
    readback_api,
    stored_booking,
    server_today,
    free_room,
    method,
    make_changes,
    fields,
):
    changes = make_changes(stored_booking, server_today, free_room)

    response = send(user_bookings_api, method, stored_booking, changes)

    assert_error(response, 400, "VALIDATION_ERROR", fields=fields)
    assert_unchanged(readback_api, stored_booking)


@pytest.mark.br("BR-11")
def test_empty_patch_is_rejected(user_bookings_api, readback_api, stored_booking):
    response = user_bookings_api.update(stored_booking["id"], {})

    # BookingPatch: minProperties 1; поле назвать нечем.
    assert_error(response, 400, "VALIDATION_ERROR")
    assert_unchanged(readback_api, stored_booking)


@pytest.mark.br("§4")
@pytest.mark.br("BR-11")
@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_put_without_required_field_is_rejected(
    user_bookings_api, readback_api, stored_booking, field
):
    payload = replace_payload(stored_booking)
    del payload[field]

    response = user_bookings_api.replace(stored_booking["id"], payload)

    assert_error(response, 400, "VALIDATION_ERROR", fields=[field])
    assert_unchanged(readback_api, stored_booking)


# --- PATCH одного поля: нарушение вместе с сохранёнными полями ------------------------

SUITE = CATEGORIES["suite"]
STANDARD = CATEGORIES["standard"]


def standard_booking():
    """Тело брони: standard, 2 ночи, 1 гость; PATCH — без смены номера."""
    return booking_payload(), None


def full_suite_booking():
    """Тело брони: suite с 4 гостями; на те же даты свободен и номер standard."""
    suite_room, standard_room = SUITE.rooms[-1], STANDARD.rooms[-1]
    payload = booking_payload_at(suite_room, *rooms_slot([suite_room, standard_room]))
    payload["guests"] = SUITE.capacity
    return payload, standard_room


# (тело брони и номер для переноса; PATCH из сохранённой брони)
CONFLICT_CASES = [
    pytest.param(
        standard_booking,
        lambda b, room: {"checkIn": shift_date(b["checkOut"], 1)},
        id="checkIn-after-stored-checkOut",
    ),
    pytest.param(
        standard_booking,
        lambda b, room: {"checkOut": shift_date(b["checkIn"], 31)},
        id="checkOut-31-nights",
    ),
    pytest.param(
        full_suite_booking,
        lambda b, room: {"roomNumber": room},
        id="suite-4-guests-to-standard",
    ),
]


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("prepare, make_patch", CONFLICT_CASES)
def test_patch_conflicting_with_stored_fields_is_rejected(
    user_bookings_api, readback_api, prepare, make_patch
):
    payload, target_room = prepare()
    created = user_bookings_api.create(payload)
    assert created.status_code == 201, f"Cannot prepare a booking: {created.text}"
    before = get_booking(readback_api, created.json()["id"])

    response = user_bookings_api.update(before["id"], make_patch(before, target_room))

    assert_error(response, 400, "VALIDATION_ERROR")
    assert_unchanged(readback_api, before)


# --- Контроль: допустимые изменения ---------------------------------------------------


@pytest.mark.br("§4")
def test_put_without_notes_clears_notes(user_bookings_api, readback_api):
    created = user_bookings_api.create({**booking_payload(), "notes": "Late check-in"})
    assert created.status_code == 201, f"Cannot prepare a booking: {created.text}"
    before = get_booking(readback_api, created.json()["id"])
    payload = replace_payload(before)
    del payload["notes"]

    response = user_bookings_api.replace(before["id"], payload)

    assert response.status_code == 200, response.text
    assert response.json()["notes"] == "", response.text
    assert get_booking(readback_api, before["id"])["notes"] == ""


@pytest.mark.br("§4")
def test_patch_of_one_field_keeps_the_others(user_bookings_api, readback_api, stored_booking):
    response = user_bookings_api.update(stored_booking["id"], {"guests": 2})

    assert response.status_code == 200, response.text
    assert response.json()["guests"] == 2, response.text
    after = get_booking(readback_api, stored_booking["id"])
    assert after["guests"] == 2, after
    # Всё, кроме guests и updatedAt, — как было (цена от гостей не зависит).
    changed = {"guests", "updatedAt"}
    assert {k: v for k, v in after.items() if k not in changed} == {
        k: v for k, v in stored_booking.items() if k not in changed
    }
