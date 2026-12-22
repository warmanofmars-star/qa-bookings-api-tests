"""BR-05: nights и totalPrice считает сервер; status новой брони — pending.

Ожидаемая цена — из таблицы REQUIREMENTS §3 (data/rooms.py), не из API.
Значения totalPrice, nights, status от клиента игнорируются (POST, PUT, PATCH:
схемы запросов не запрещают лишние поля).

Read-back GET — без проверки контракта, а totalPrice в нём сравнивается как
число: тип поля охраняют отдельные тесты (#1), один дефект — одно падение.
"""

import pytest

from data.builders import (
    booking_payload_at,
    category_slot,
    replace_payload,
    room_slot,
    rooms_slot,
    shift_date,
)
from data.rooms import expected_price

pytestmark = pytest.mark.br("BR-05")

NEW_NOTES = "Changed by autotest"

# Ложные значения от клиента: правдоподобные, но не совпадают с правильными.
CLIENT_VALUES = [
    pytest.param("totalPrice", 1, id="totalPrice"),
    pytest.param("nights", 7, id="nights"),
    pytest.param("status", "confirmed", id="status"),
]


def create_booking(api, payload):
    """Создаёт бронь для подготовки; ждёт 201."""
    response = api.create(payload)
    assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"
    return response.json()


def assert_price(booking, room_number, nights, where):
    """nights и totalPrice брони (totalPrice — как число) равны расчётным."""
    expected = {"nights": nights, "totalPrice": expected_price(room_number, nights)}
    actual = {"nights": booking["nights"], "totalPrice": float(booking["totalPrice"])}
    assert actual == expected, f"{where}: room {room_number}, {nights} night(s): {booking}"


def assert_stored_price(readback_api, booking_id, room_number, nights):
    """Сохранённая бронь (повторный GET) с расчётной ценой."""
    response = readback_api.get(booking_id)
    assert response.status_code == 200, response.text
    stored = response.json()
    assert stored["roomNumber"] == room_number, stored
    assert_price(stored, room_number, nights, "Stored booking")
    return stored


# --- Цена при создании ------------------------------------------------------------------

# Граничные номера категорий и ночи 1 / несколько / 30: у каждой категории две
# разные длины, каждая длина встречается в двух категориях.
CREATE_CASES = [
    pytest.param(1, 1, id="standard-room1-1night"),
    pytest.param(30, 3, id="standard-room30-3nights"),
    pytest.param(31, 30, id="deluxe-room31-30nights"),
    pytest.param(45, 1, id="deluxe-room45-1night"),
    pytest.param(46, 3, id="suite-room46-3nights"),
    pytest.param(50, 30, id="suite-room50-30nights"),
]


@pytest.mark.parametrize("room_number, nights", CREATE_CASES)
def test_price_on_create(user_bookings_api, room_number, nights):
    payload = booking_payload_at(*room_slot(room_number, nights))

    response = user_bookings_api.create(payload)

    assert response.status_code == 201, response.text
    booking = response.json()
    assert booking["status"] == "pending", booking
    assert_price(booking, room_number, nights, "Created booking")


# --- Значения клиента игнорируются ------------------------------------------------------


@pytest.mark.parametrize("field, value", CLIENT_VALUES)
def test_client_values_ignored_on_create(user_bookings_api, readback_api, field, value):
    room_number, check_in, check_out = category_slot("deluxe", nights=2)
    payload = {**booking_payload_at(room_number, check_in, check_out), field: value}

    response = user_bookings_api.create(payload)

    assert response.status_code == 201, response.text
    booking = response.json()
    assert booking["status"] == "pending", booking
    assert_price(booking, room_number, 2, "Created booking")
    stored = assert_stored_price(readback_api, booking["id"], room_number, 2)
    assert stored["status"] == "pending", stored


@pytest.mark.parametrize("field, value", CLIENT_VALUES)
def test_client_values_ignored_on_put(user_bookings_api, readback_api, field, value):
    room_number, *dates = category_slot("suite", nights=2)
    booking = create_booking(user_bookings_api, booking_payload_at(room_number, *dates))
    payload = {**replace_payload(booking, notes=NEW_NOTES), field: value}

    response = user_bookings_api.replace(booking["id"], payload)

    assert response.status_code == 200, response.text
    updated = response.json()
    assert (updated["notes"], updated["status"]) == (NEW_NOTES, "pending"), updated
    assert_price(updated, room_number, 2, "Replaced booking")
    stored = assert_stored_price(readback_api, booking["id"], room_number, 2)
    assert (stored["notes"], stored["status"]) == (NEW_NOTES, "pending"), stored


@pytest.mark.parametrize("field, value", CLIENT_VALUES)
def test_client_values_ignored_on_patch(user_bookings_api, readback_api, field, value):
    room_number, *dates = category_slot("standard", nights=2)
    booking = create_booking(user_bookings_api, booking_payload_at(room_number, *dates))

    # Вместе с допустимым полем: PATCH только из серверных полей — открытый вопрос.
    response = user_bookings_api.update(booking["id"], {"notes": NEW_NOTES, field: value})

    assert response.status_code == 200, response.text
    updated = response.json()
    assert (updated["notes"], updated["status"]) == (NEW_NOTES, "pending"), updated
    assert_price(updated, room_number, 2, "Patched booking")
    stored = assert_stored_price(readback_api, booking["id"], room_number, 2)
    assert (stored["notes"], stored["status"]) == (NEW_NOTES, "pending"), stored


# --- Пересчёт при изменении -------------------------------------------------------------


@pytest.mark.parametrize(
    "days, nights",
    [
        pytest.param({"checkOut": 5}, 5, id="checkOut-later"),
        pytest.param({"checkIn": 1, "checkOut": 4}, 3, id="both-dates"),
    ],
)
def test_price_recalculated_after_patch_dates(user_bookings_api, readback_api, days, nights):
    room_number, *dates = category_slot("deluxe", nights=2)
    booking = create_booking(user_bookings_api, booking_payload_at(room_number, *dates))
    # Новые даты — смещения в днях от прежнего checkIn, в той же ячейке сетки.
    fields = {name: shift_date(dates[0], offset) for name, offset in days.items()}

    response = user_bookings_api.update(booking["id"], fields)

    assert response.status_code == 200, response.text
    assert_price(response.json(), room_number, nights, "Patched booking")
    assert_stored_price(readback_api, booking["id"], room_number, nights)


@pytest.mark.parametrize(
    "from_room, to_room",
    [
        pytest.param(30, 31, id="standard->deluxe"),
        pytest.param(45, 46, id="deluxe->suite"),
        pytest.param(50, 1, id="suite->standard"),
    ],
)
def test_price_recalculated_after_patch_room(user_bookings_api, readback_api, from_room, to_room):
    check_in, check_out = rooms_slot([from_room, to_room], nights=3)
    booking = create_booking(user_bookings_api, booking_payload_at(from_room, check_in, check_out))

    response = user_bookings_api.update(booking["id"], {"roomNumber": to_room})

    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["roomNumber"] == to_room, updated
    assert_price(updated, to_room, 3, "Patched booking")
    assert_stored_price(readback_api, booking["id"], to_room, 3)


def test_price_recalculated_after_put(user_bookings_api, readback_api):
    # standard, 2 ночи → suite, 4 ночи: меняются и номер, и длина.
    check_in, _ = rooms_slot([1, 50], nights=4)
    two_nights = booking_payload_at(1, check_in, shift_date(check_in, 2))
    booking = create_booking(user_bookings_api, two_nights)
    payload = replace_payload(booking, roomNumber=50, checkOut=shift_date(check_in, 4))

    response = user_bookings_api.replace(booking["id"], payload)

    assert response.status_code == 200, response.text
    assert_price(response.json(), 50, 4, "Replaced booking")
    assert_stored_price(readback_api, booking["id"], 50, 4)
