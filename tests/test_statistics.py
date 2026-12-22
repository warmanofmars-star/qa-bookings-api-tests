"""BR-10: GET /api/statistics — total, byStatus, byCategory, totalRevenue.

Проверяем разницу снимков до и после действия (utils/statistics.py), а не
абсолютные числа: они зависят от учебных и чужих данных. Тесты идут
последовательно, поэтому между снимками статистику меняет только сам тест.

total, byStatus и byCategory считают все брони, отменённые тоже: в примере
openapi.yaml total = сумма byStatus = сумма byCategory (18 = 7+8+3 = 9+6+3).
totalRevenue — сумма totalPrice только confirmed. Цена — из REQUIREMENTS §3.
"""

import pytest

from api.bookings_api import BookingsApi
from data.builders import booking_payload_at, category_slot, shift_date
from data.rooms import expected_price
from utils.statistics import FIELDS, StatisticsWatch, take_snapshot

pytestmark = pytest.mark.br("BR-10")

NIGHTS = 2


def booking_payload_in(category, nights=NIGHTS):
    """Тело брони в номере категории на свободный слот."""
    return booking_payload_at(*category_slot(category, nights))


def counted(status, category, revenue=0):
    """Ожидаемые изменения от одной брони: total, статус, категория, выручка."""
    changes = {"total": 1, f"byStatus.{status}": 1, f"byCategory.{category}": 1}
    if revenue:
        changes["totalRevenue"] = revenue
    return changes


def negated(changes):
    return {field: -delta for field, delta in changes.items()}


@pytest.fixture
def watch_anna_admin(user_statistics_api, admin_statistics_api):
    """Фабрика: снимки статистики anna (own) и admin (all) — в момент вызова."""
    return lambda: StatisticsWatch(anna=user_statistics_api, admin=admin_statistics_api)


# --- Создание ---------------------------------------------------------------------------


@pytest.mark.parametrize("category", ["standard", "deluxe", "suite"])
def test_created_booking_is_counted(user_bookings_api, watch_anna_admin, category):
    watch = watch_anna_admin()

    response = user_bookings_api.create(booking_payload_in(category))

    assert response.status_code == 201, response.text
    # pending: выручка не меняется.
    expected = counted("pending", category)
    watch.assert_changes(anna=expected, admin=expected)


def test_booking_of_other_user_changes_only_own_and_admin_statistics(
    user_bookings_api, user_statistics_api, other_user_statistics_api, admin_statistics_api
):
    watch = StatisticsWatch(
        anna=user_statistics_api, mark=other_user_statistics_api, admin=admin_statistics_api
    )

    response = user_bookings_api.create(booking_payload_in("standard"))

    assert response.status_code == 201, response.text
    expected = counted("pending", "standard")
    watch.assert_changes(anna=expected, mark={}, admin=expected)


# --- Смена статуса ----------------------------------------------------------------------


def moved(from_status, to_status, revenue=0):
    """Бронь переходит из статуса в статус: total и категория прежние."""
    changes = {f"byStatus.{from_status}": -1, f"byStatus.{to_status}": 1}
    if revenue:
        changes["totalRevenue"] = revenue
    return changes


def test_confirm_adds_price_to_revenue(user_bookings_api, admin_bookings_api, watch_anna_admin):
    payload = booking_payload_in("deluxe")
    response = user_bookings_api.create(payload)
    assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"
    watch = watch_anna_admin()

    response = admin_bookings_api.change_status(response.json()["id"], "confirmed")

    assert response.status_code == 200, response.text
    price = expected_price(payload["roomNumber"], NIGHTS)
    expected = moved("pending", "confirmed", revenue=price)
    watch.assert_changes(anna=expected, admin=expected)


def test_cancel_confirmed_removes_price_from_revenue(
    booking_in_status, user_bookings_api, watch_anna_admin
):
    payload = booking_payload_in("suite")
    booking = booking_in_status("confirmed", payload)
    watch = watch_anna_admin()

    response = user_bookings_api.change_status(booking["id"], "cancelled")

    assert response.status_code == 200, response.text
    price = expected_price(payload["roomNumber"], NIGHTS)
    expected = moved("confirmed", "cancelled", revenue=-price)
    watch.assert_changes(anna=expected, admin=expected)


def test_cancel_pending_keeps_revenue(booking_in_status, user_bookings_api, watch_anna_admin):
    booking = booking_in_status("pending", booking_payload_in("standard"))
    watch = watch_anna_admin()

    response = user_bookings_api.change_status(booking["id"], "cancelled")

    assert response.status_code == 200, response.text
    expected = moved("pending", "cancelled")
    watch.assert_changes(anna=expected, admin=expected)


# --- Изменение цены и удаление ----------------------------------------------------------


@pytest.mark.br("BR-05")
def test_price_change_of_confirmed_booking_changes_revenue(
    booking_in_status, user_bookings_api, watch_anna_admin
):
    payload = booking_payload_in("deluxe", nights=2)
    booking = booking_in_status("confirmed", payload)
    watch = watch_anna_admin()

    # 2 ночи → 5 ночей в том же слоте: выручка растёт на 3 ночи.
    longer = {"checkOut": shift_date(payload["checkIn"], 5)}
    response = user_bookings_api.update(booking["id"], longer)

    assert response.status_code == 200, response.text
    room = payload["roomNumber"]
    revenue = expected_price(room, 5) - expected_price(room, 2)
    watch.assert_changes(anna={"totalRevenue": revenue}, admin={"totalRevenue": revenue})


@pytest.mark.br("BR-09")
def test_deleted_booking_is_not_counted(booking_in_status, admin_bookings_api, watch_anna_admin):
    # confirmed — чтобы заодно проверить выручку.
    payload = booking_payload_in("suite")
    booking = booking_in_status("confirmed", payload)
    watch = watch_anna_admin()

    response = admin_bookings_api.delete(booking["id"])

    assert response.status_code == 204, response.text
    price = expected_price(payload["roomNumber"], NIGHTS)
    expected = negated(counted("confirmed", "suite", revenue=price))
    watch.assert_changes(anna=expected, admin=expected)


# --- Согласованность --------------------------------------------------------------------


# Зритель → (фикстура токена, фикстура клиента статистики).
VIEWERS = {
    "user": ("user_token", "user_statistics_api"),
    "admin": ("admin_token", "admin_statistics_api"),
}


@pytest.mark.parametrize("viewer", VIEWERS)
def test_statistics_counts_add_up(request, user_bookings_api, viewer):
    # Хотя бы одна бронь у anna — суммы не пустые.
    response = user_bookings_api.create(booking_payload_in("standard"))
    assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"

    stats = take_snapshot(request.getfixturevalue(VIEWERS[viewer][1]))

    totals = {
        "total": stats["total"],
        "sum of byStatus": sum(stats[f] for f in FIELDS if f.startswith("byStatus.")),
        "sum of byCategory": sum(stats[f] for f in FIELDS if f.startswith("byCategory.")),
    }
    assert len(set(totals.values())) == 1, f"Totals differ for {viewer}: {totals}"


@pytest.mark.br("BR-09")
@pytest.mark.parametrize("viewer", VIEWERS)
def test_statistics_total_matches_booking_list_after_delete(
    request, base_url, user_bookings_api, admin_bookings_api, viewer
):
    # Тест сам создаёт и удаляет бронь: удаление в этом прогоне есть всегда,
    # результат не зависит от соседних тестов и от состояния базы.
    response = user_bookings_api.create(booking_payload_in("standard"))
    assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"
    booking_id = response.json()["id"]
    response = admin_bookings_api.delete(booking_id)
    assert response.status_code == 204, f"Cannot delete booking {booking_id}: {response.text}"
    token, statistics_fixture = VIEWERS[viewer]
    # Список — без проверки контракта: контракт GET /api/bookings охраняют другие тесты.
    list_api = BookingsApi(base_url, request.getfixturevalue(token), check_contract=False)

    statistics_total = take_snapshot(request.getfixturevalue(statistics_fixture))["total"]
    response = list_api.list(limit=1)

    assert response.status_code == 200, response.text
    list_total = response.json()["total"]
    relation = "greater than" if statistics_total > list_total else "less than"
    assert statistics_total == list_total, (
        f"Statistics total is {relation} GET /api/bookings total for {viewer}: "
        f"{statistics_total} vs {list_total} (after DELETE of booking {booking_id})"
    )
