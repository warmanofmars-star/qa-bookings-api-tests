"""BR-04: активные брони одного номера не пересекаются по датам.

Периоды полуоткрытые [checkIn, checkOut): заезд в день выезда предыдущего
гостя — не пересечение. Правило действует при создании, PUT и PATCH,
учитывает только активные брони (pending, confirmed) и все брони номера,
а не только брони одного владельца.

Каждый тест получает своё окно дат (reserve_window): кроме броней самого теста,
в этих номерах на эти даты ничего нет. Даты — смещения в днях от начала окна.
Бронь A создаёт anna в номере R на [+10, +15); бронь B по умолчанию создаёт mark.
"""

import pytest

from data.builders import booking_payload_at, replace_payload, reserve_window, window_period
from utils.assertions import assert_error

pytestmark = pytest.mark.br("BR-04")

A_DAYS = (10, 15)  # период брони A от начала окна
NEW_NOTES = "Changed by autotest"

# Периоды, частично пересекающие A [+10, +15): для создания брони и для availability.
PARTIAL_OVERLAPS = [
    pytest.param((8, 12), id="partial-left"),
    pytest.param((13, 18), id="partial-right"),
    pytest.param((11, 13), id="inside"),
    pytest.param((8, 18), id="outside"),
]


def payload_in(window_start, room, days):
    """Тело брони в номере room на период days = (первый день, день выезда) окна."""
    return booking_payload_at(room, *window_period(window_start, *days))


def create_booking(api, payload):
    """Создаёт бронь, которая нужна как подготовка; ждёт 201."""
    response = api.create(payload)
    assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"
    return response.json()


def get_booking(readback_api, booking_id):
    """Текущая бронь для проверки результата; без проверки контракта GET."""
    response = readback_api.get(booking_id)
    assert response.status_code == 200, response.text
    return response.json()


# --- Создание брони -------------------------------------------------------


@pytest.mark.parametrize("days", [pytest.param(A_DAYS, id="same-period"), *PARTIAL_OVERLAPS])
def test_overlapping_booking_is_rejected(booking_in_status, other_user_bookings_api, days):
    start, (room,) = reserve_window()
    booking_in_status("pending", payload_in(start, room, A_DAYS))

    response = other_user_bookings_api.create(payload_in(start, room, days))

    assert_error(response, 409, "BOOKING_OVERLAP")


@pytest.mark.parametrize("days", [(5, 10), (15, 20)], ids=["touching-before", "touching-after"])
def test_touching_booking_is_accepted(booking_in_status, other_user_bookings_api, days):
    start, (room,) = reserve_window()
    booking_in_status("pending", payload_in(start, room, A_DAYS))
    payload = payload_in(start, room, days)

    response = other_user_bookings_api.create(payload)

    assert response.status_code == 201, response.text
    booking = response.json()
    assert (booking["roomNumber"], booking["checkIn"], booking["checkOut"]) == (
        payload["roomNumber"],
        payload["checkIn"],
        payload["checkOut"],
    ), booking


def test_cancelled_booking_does_not_block_room(booking_in_status, other_user_bookings_api):
    start, (room,) = reserve_window()
    booking_in_status("cancelled", payload_in(start, room, A_DAYS))

    response = other_user_bookings_api.create(payload_in(start, room, A_DAYS))

    assert response.status_code == 201, response.text


def test_confirmed_booking_blocks_room(booking_in_status, other_user_bookings_api):
    start, (room,) = reserve_window()
    booking_in_status("confirmed", payload_in(start, room, A_DAYS))

    response = other_user_bookings_api.create(payload_in(start, room, A_DAYS))

    assert_error(response, 409, "BOOKING_OVERLAP")


def test_same_dates_in_other_room_are_accepted(booking_in_status, other_user_bookings_api):
    start, (room, other_room) = reserve_window(rooms=2)
    booking_in_status("pending", payload_in(start, room, A_DAYS))

    response = other_user_bookings_api.create(payload_in(start, other_room, A_DAYS))

    assert response.status_code == 201, response.text


def test_owner_cannot_book_own_period_twice(booking_in_status, user_bookings_api):
    """Контроль: правило не зависит от владельца — свой же период тоже 409."""
    start, (room,) = reserve_window()
    booking_in_status("pending", payload_in(start, room, A_DAYS))

    response = user_bookings_api.create(payload_in(start, room, A_DAYS))

    assert_error(response, 409, "BOOKING_OVERLAP")


# --- Изменение брони (PUT / PATCH) ----------------------------------------


@pytest.mark.parametrize("change", ["patch-dates", "put-dates", "patch-room"])
def test_moving_booking_into_overlap_is_rejected(
    booking_in_status, other_user_bookings_api, readback_api, change
):
    """B (mark) пытаются передвинуть на занятый A период; B не должна измениться."""
    start, (room, other_room) = reserve_window(rooms=2)
    booking_in_status("pending", payload_in(start, room, A_DAYS))
    if change == "patch-room":
        # B на тех же датах, что A, но в другом номере; переносим в номер R.
        b = create_booking(other_user_bookings_api, payload_in(start, other_room, A_DAYS))
    else:
        # B в том же номере R, отдельно от A; сдвигаем даты на [+12, +17).
        b = create_booking(other_user_bookings_api, payload_in(start, room, (20, 25)))
    before = get_booking(readback_api, b["id"])
    check_in, check_out = window_period(start, 12, 17)

    if change == "patch-dates":
        response = other_user_bookings_api.update(
            b["id"], {"checkIn": check_in, "checkOut": check_out}
        )
    elif change == "put-dates":
        body = replace_payload(before, checkIn=check_in, checkOut=check_out)
        response = other_user_bookings_api.replace(b["id"], body)
    else:
        response = other_user_bookings_api.update(b["id"], {"roomNumber": room})

    assert_error(response, 409, "BOOKING_OVERLAP")
    assert get_booking(readback_api, b["id"]) == before


def test_moved_booking_blocks_its_new_room(
    booking_in_status, user_bookings_api, other_user_bookings_api, readback_api
):
    """После PATCH roomNumber бронь занимает новый номер: второй раз его не забронировать."""
    start, (room, other_room) = reserve_window(rooms=2)
    a = booking_in_status("pending", payload_in(start, room, A_DAYS))
    moved = user_bookings_api.update(a["id"], {"roomNumber": other_room})
    assert moved.status_code == 200, f"Cannot move the booking: {moved.text}"
    after = get_booking(readback_api, a["id"])
    assert after["roomNumber"] == other_room, f"The booking is not moved: {after}"

    response = other_user_bookings_api.create(payload_in(start, other_room, A_DAYS))

    assert_error(response, 409, "BOOKING_OVERLAP")


def test_put_onto_own_dates_is_accepted(booking_in_status, user_bookings_api, readback_api):
    """Проверка пересечений исключает саму бронь: PUT на её же даты — 200."""
    start, (room,) = reserve_window()
    a = booking_in_status("pending", payload_in(start, room, A_DAYS))

    response = user_bookings_api.replace(a["id"], replace_payload(a, notes=NEW_NOTES))

    assert response.status_code == 200, response.text
    assert response.json()["notes"] == NEW_NOTES, response.text
    after = get_booking(readback_api, a["id"])
    assert after["notes"] == NEW_NOTES, after
    assert (after["checkIn"], after["checkOut"]) == (a["checkIn"], a["checkOut"]), after


def test_patch_overlapping_own_old_period_is_accepted(
    booking_in_status, user_bookings_api, readback_api
):
    """Новый период A [+11, +16) пересекает её же старый [+10, +15) — это не конфликт."""
    start, (room,) = reserve_window()
    a = booking_in_status("pending", payload_in(start, room, A_DAYS))
    check_in, check_out = window_period(start, 11, 16)

    response = user_bookings_api.update(a["id"], {"checkIn": check_in, "checkOut": check_out})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["checkIn"], body["checkOut"]) == (check_in, check_out), body
    after = get_booking(readback_api, a["id"])
    assert (after["checkIn"], after["checkOut"]) == (check_in, check_out), after


# --- GET /api/rooms/availability ------------------------------------------


def available_rooms(rooms_api, window_start, days):
    """Номера standard, свободные для 1 гостя на период days окна."""
    check_in, check_out = window_period(window_start, *days)
    response = rooms_api.availability(
        checkIn=check_in, checkOut=check_out, guests=1, category="standard"
    )
    assert response.status_code == 200, response.text
    return [room["number"] for room in response.json()["items"]]


def test_availability_hides_booked_room(booking_in_status, rooms_api):
    start, (room, other_room) = reserve_window(rooms=2)
    booking_in_status("pending", payload_in(start, room, A_DAYS))

    available = available_rooms(rooms_api, start, A_DAYS)

    assert room not in available, available
    # Контроль: свободный номер того же окна в выдаче есть — выдача не пустая «вообще».
    assert other_room in available, available


@pytest.mark.parametrize("days", PARTIAL_OVERLAPS)
def test_availability_hides_partially_overlapping_room(booking_in_status, rooms_api, days):
    """Номер скрыт, даже если запрошенный период задевает бронь лишь частично."""
    start, (room, other_room) = reserve_window(rooms=2)
    booking_in_status("pending", payload_in(start, room, A_DAYS))

    available = available_rooms(rooms_api, start, days)

    assert room not in available, available
    assert other_room in available, available


@pytest.mark.parametrize("days", [(5, 10), (15, 20)], ids=["touching-before", "touching-after"])
def test_availability_period_is_half_open(booking_in_status, rooms_api, days):
    start, (room,) = reserve_window()
    booking_in_status("pending", payload_in(start, room, A_DAYS))

    available = available_rooms(rooms_api, start, days)

    assert room in available, available


def test_availability_ignores_cancelled_booking(booking_in_status, rooms_api):
    start, (room,) = reserve_window()
    booking_in_status("cancelled", payload_in(start, room, A_DAYS))

    available = available_rooms(rooms_api, start, A_DAYS)

    assert room in available, available
