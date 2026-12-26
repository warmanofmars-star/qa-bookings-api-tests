"""Одновременные запросы: BR-04, BR-06 и уникальный e-mail при регистрации (§8).

Два запроса уходят вместе (utils/concurrency.py); правило разрешает успех только
одному. Каждый тест играет до 20 засчитанных раундов (CONCURRENCY_ROUNDS), каждый — на
новых данных, и падает на первом нарушении. После ответов смотрим, что осталось на сервере: два
«правильных» кода ещё не значат, что правило соблюдено.

Чтение состояния — от admin, без проверки контракта (readback_api).
"""

import uuid

import pytest

from data.builders import (
    booking_payload,
    booking_payload_at,
    replace_payload,
    reserve_window,
    user_payload,
    window_period,
)
from utils.concurrency import assert_one_winner, counted_rounds

ACTIVE = ("pending", "confirmed")
WHOLE_WINDOW = (0, 32)
TARGET_DAYS = (20, 25)  # период, за который спорят запросы


# --- Состояние на сервере -------------------------------------------------------------


def active_in_slot(readback_api, room, window_start, days):
    """Активные брони номера, которые пересекают период days: в окне только брони теста."""
    window_in, window_out = window_period(window_start, *WHOLE_WINDOW)
    check_in, check_out = window_period(window_start, *days)
    response = readback_api.list(
        roomNumber=room, checkInFrom=window_in, checkInTo=window_out, limit=100
    )
    assert response.status_code == 200, f"Cannot read the slot: {response.text}"
    return [
        item
        for item in response.json()["items"]
        if item["status"] in ACTIVE and item["checkIn"] < check_out and item["checkOut"] > check_in
    ]


def assert_one_booking_in_slot(readback_api, played, winner):
    """Один успех, второй — 409 BOOKING_OVERLAP; в слоте одна активная бронь."""
    room, window_start = played.data
    bookings = active_in_slot(readback_api, room, window_start, TARGET_DAYS)
    check_in, check_out = window_period(window_start, *TARGET_DAYS)
    listed = ", ".join(f"{item['id']} {item['status']}" for item in bookings) or "none"
    assert_one_winner(
        played,
        winner,
        "409 BOOKING_OVERLAP",
        expected="1 active booking(s) in the slot",
        found=f"{len(bookings)} active booking(s) in the slot",
        details=f"room {room}, [{check_in}, {check_out}): {listed}",
    )


# --- BR-04: один номер, один период ---------------------------------------------------


@pytest.mark.br("BR-04")
def test_concurrent_creates_of_one_slot(user_bookings_api, other_user_bookings_api, readback_api):
    """anna и mark одновременно бронируют один номер на один период."""

    def prepare():
        window_start, (room,) = reserve_window()
        period = window_period(window_start, *TARGET_DAYS)
        calls = [
            api.create_call(booking_payload_at(room, *period))
            for api in (user_bookings_api, other_user_bookings_api)
        ]
        return calls, (room, window_start)

    for played in counted_rounds(prepare):
        assert_one_booking_in_slot(readback_api, played, winner="201")


def two_bookings_in_one_room(user_bookings_api, other_user_bookings_api):
    """Брони anna и mark в одном номере в разные даты: обе можно перенести на TARGET_DAYS."""
    window_start, (room,) = reserve_window()
    bookings = []
    for api, days in ((user_bookings_api, (0, 5)), (other_user_bookings_api, (10, 15))):
        response = api.create(booking_payload_at(room, *window_period(window_start, *days)))
        assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"
        bookings.append((api, response.json()))
    return room, window_start, bookings


@pytest.mark.br("BR-04")
def test_concurrent_patches_of_dates_to_one_slot(
    user_bookings_api, other_user_bookings_api, readback_api
):
    """Две брони одного номера одновременно переносят на один период: PATCH только дат."""

    def prepare():
        room, window_start, bookings = two_bookings_in_one_room(
            user_bookings_api, other_user_bookings_api
        )
        check_in, check_out = window_period(window_start, *TARGET_DAYS)
        dates = {"checkIn": check_in, "checkOut": check_out}
        return [api.update_call(b["id"], dates) for api, b in bookings], (room, window_start)

    for played in counted_rounds(prepare):
        assert_one_booking_in_slot(readback_api, played, winner="200")


@pytest.mark.br("BR-04")
def test_concurrent_puts_to_one_slot(user_bookings_api, other_user_bookings_api, readback_api):
    """То же, что PATCH дат, но полной заменой брони."""

    def prepare():
        room, window_start, bookings = two_bookings_in_one_room(
            user_bookings_api, other_user_bookings_api
        )
        check_in, check_out = window_period(window_start, *TARGET_DAYS)
        calls = [
            api.replace_call(b["id"], replace_payload(b, checkIn=check_in, checkOut=check_out))
            for api, b in bookings
        ]
        return calls, (room, window_start)

    for played in counted_rounds(prepare):
        assert_one_booking_in_slot(readback_api, played, winner="200")


# --- BR-06: переход из pending только один ---------------------------------------------


@pytest.mark.br("BR-06")
def test_concurrent_confirmations_of_one_booking(
    user_bookings_api, admin_bookings_api, readback_api
):
    """admin дважды одновременно подтверждает бронь: второй переход — confirmed → confirmed."""

    def prepare():
        response = user_bookings_api.create(booking_payload())
        assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"
        booking_id = response.json()["id"]
        calls = [admin_bookings_api.change_status_call(booking_id, "confirmed") for _ in range(2)]
        return calls, booking_id

    for played in counted_rounds(prepare):
        response = readback_api.get(played.data)
        assert response.status_code == 200, f"Cannot read the booking: {response.text}"
        assert_one_winner(
            played,
            winner="200",
            loser="409 INVALID_STATUS_TRANSITION",
            expected="status confirmed",
            found=f"status {response.json()['status']}",
            details=f"booking {played.data}",
        )


# --- §8: один e-mail — один пользователь ------------------------------------------------


@pytest.mark.br("§8")
def test_concurrent_registrations_with_one_email(register_api, created_users, users_db):
    """Два человека одновременно регистрируются с одним e-mail.

    Пароль общий: уборка входит от имени каждого созданного пользователя, а при двух
    пользователях с одним e-mail сервер может выбрать любого.
    """

    def prepare():
        first = user_payload(created_users)
        second = {**first, "name": f"Autotest User {uuid.uuid4().hex[:8]}"}
        return [register_api.register_call(body) for body in (first, second)], first["email"]

    for played in counted_rounds(prepare):
        users = users_db.find_by_email(played.data)
        assert_one_winner(
            played,
            winner="201",
            loser="409 EMAIL_ALREADY_REGISTERED",
            expected="1 user(s) with this e-mail",
            found=f"{len(users)} user(s) with this e-mail",
            details=", ".join(str(user["_id"]) for user in users) or "none",
        )
