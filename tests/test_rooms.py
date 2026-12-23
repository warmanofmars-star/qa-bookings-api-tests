"""Номера: GET /api/rooms и GET /api/rooms/{number} — REQUIREMENTS.md §2, §3, BR-11.

Номера — справочник: тесты ничего не создают. Ожидаемое — из таблицы §3
(data/rooms.py), а не из ответа сервера. Контракт каждого ответа проверяет RoomsApi.
"""

from datetime import timedelta

import pytest

from api.rooms_api import RoomsApi
from data.rooms import ALL_ROOMS, CATEGORIES, room_fields, rooms_matching
from utils.assertions import assert_error
from utils.contract import describe_response

pytestmark = pytest.mark.br("§3")

BOUNDARY_ROOMS = [1, 30, 31, 45, 46, 50]  # границы категорий §3


def table_mismatches(items):
    """Номера, у которых category, capacity или pricePerNight не как в §3."""
    lines = []
    for room in items:
        expected = room_fields(room["number"]) if room["number"] in ALL_ROOMS else None
        actual = {field: room.get(field) for field in ("category", "capacity", "pricePerNight")}
        if actual != expected:
            lines.append(f"room {room['number']}: expected {expected}, got {actual}")
    return lines


def assert_room_list(response, expected_numbers):
    """200, номера ровно expected_numbers по возрастанию, total = числу items, поля по §3."""
    where = describe_response(response)
    assert response.status_code == 200, where
    body = response.json()
    numbers = [room["number"] for room in body["items"]]
    assert numbers == expected_numbers, (
        f"Rooms differ from §3: missing {sorted(set(expected_numbers) - set(numbers))}, "
        f"unexpected {sorted(set(numbers) - set(expected_numbers))}, "
        f"sorted by number: {numbers == sorted(numbers)}.\n{where}"
    )
    assert body["total"] == len(body["items"]), f"total != number of items.\n{where}"
    mismatches = table_mismatches(body["items"])
    assert not mismatches, "Rooms do not match §3:\n" + "\n".join(mismatches) + f"\n{where}"


# --- GET /api/rooms --------------------------------------------------------------------


def test_room_list_matches_table(rooms_api):
    """50 номеров по возрастанию number, поля по §3; клиент без токена."""
    assert_room_list(rooms_api.list(), ALL_ROOMS)


@pytest.mark.parametrize("category", CATEGORIES)
def test_room_list_by_category(rooms_api, category):
    response = rooms_api.list(category=category)
    assert_room_list(response, rooms_matching(category=category))


@pytest.mark.parametrize("min_capacity", [1, 2, 3, 4])
def test_room_list_by_min_capacity(rooms_api, min_capacity):
    response = rooms_api.list(minCapacity=min_capacity)
    assert_room_list(response, rooms_matching(min_capacity=min_capacity))


# Ровно цена категории (входит: pricePerNight <= maxPrice) и чуть ниже (не входит).
MAX_PRICES = [
    *(pytest.param(c.price_per_night, id=f"{c.name}-price") for c in CATEGORIES.values()),
    *(
        pytest.param(round(c.price_per_night - 0.01, 2), id=f"below-{c.name}")
        for c in CATEGORIES.values()
    ),
    pytest.param(140.5, id="fraction"),  # между ценами deluxe и suite
]


@pytest.mark.parametrize("max_price", MAX_PRICES)
def test_room_list_by_max_price(rooms_api, max_price):
    response = rooms_api.list(maxPrice=max_price)
    assert_room_list(response, rooms_matching(max_price=max_price))


# Фильтры объединяются через И; часть сочетаний даёт пустой результат.
COMBINED = [
    pytest.param("deluxe", 3, 140, id="deluxe-3-140"),
    pytest.param("suite", 4, 260, id="suite-4-260"),
    pytest.param("standard", 2, 100.5, id="standard-2-100.5"),
    pytest.param("standard", 3, 260, id="empty-standard-capacity"),
    pytest.param("suite", 1, 200, id="empty-suite-price"),
    pytest.param("deluxe", 4, 139.99, id="empty-deluxe-both"),
]


@pytest.mark.parametrize("category, min_capacity, max_price", COMBINED)
def test_room_list_by_all_filters(rooms_api, category, min_capacity, max_price):
    response = rooms_api.list(category=category, minCapacity=min_capacity, maxPrice=max_price)
    assert_room_list(response, rooms_matching(category, min_capacity, max_price))


@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "field, value",
    [
        pytest.param("category", "lux", id="category-unknown"),
        pytest.param("minCapacity", 0, id="minCapacity-0"),
        pytest.param("minCapacity", 5, id="minCapacity-5"),
        pytest.param("minCapacity", "abc", id="minCapacity-abc"),
        pytest.param("maxPrice", 0, id="maxPrice-0"),
        pytest.param("maxPrice", -1, id="maxPrice-minus-1"),
        pytest.param("maxPrice", "abc", id="maxPrice-abc"),
    ],
)
def test_invalid_room_filter_is_rejected(rooms_api, field, value):
    assert_error(rooms_api.list(**{field: value}), 400, "VALIDATION_ERROR", [field])


# --- GET /api/rooms/{number} -----------------------------------------------------------


@pytest.mark.parametrize("number", BOUNDARY_ROOMS)
def test_room_by_number_matches_table_and_list(rooms_api, number):
    """Поля по §3; тот же номер в списке совпадает по всем полям."""
    response = rooms_api.get(number)

    where = describe_response(response)
    assert response.status_code == 200, where
    room = response.json()
    assert room["number"] == number, where
    assert not table_mismatches([room]), f"{table_mismatches([room])}\n{where}"

    # Список — без проверки контракта: его охраняют тесты списка выше.
    listed = RoomsApi(rooms_api.base_url, check_contract=False).list()
    assert listed.status_code == 200, describe_response(listed)
    in_list = [item for item in listed.json()["items"] if item["number"] == number]
    assert in_list == [room], f"GET /api/rooms has {in_list} for room {number}.\n{where}"


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("number", ["0", "-1", "abc", "1.5"])
def test_invalid_room_number_is_rejected(rooms_api, number):
    # Поле — имя параметра пути из openapi.yaml.
    assert_error(rooms_api.get(number), 400, "VALIDATION_ERROR", ["number"])


@pytest.mark.br("BR-11")
def test_missing_room_is_not_found(rooms_api):
    assert_error(rooms_api.get(51), 404, "NOT_FOUND")


# --- Доступ (§2: номера смотрит и анонимный посетитель) ------------------------------


ROOM_OPERATIONS = {
    "list": lambda api, period: api.list(),
    "room": lambda api, period: api.get(12),
    "availability": lambda api, period: api.availability(checkIn=period[0], checkOut=period[1]),
}


@pytest.mark.br("§2")
@pytest.mark.parametrize("operation", ROOM_OPERATIONS)
@pytest.mark.parametrize("viewer", ["anna", "mark", "admin"])
def test_rooms_with_token_answer_as_anonymous(
    base_url, rooms_api, token_of, viewer, operation, server_today
):
    """С токеном любого пользователя ответ тот же, что без токена: 200 и то же тело."""
    far = server_today + timedelta(days=4000)  # период, где броней нет и не будет
    period = far.isoformat(), (far + timedelta(days=1)).isoformat()
    call = ROOM_OPERATIONS[operation]

    anonymous = call(rooms_api, period)
    with_token = call(RoomsApi(base_url, token_of(viewer)), period)

    assert anonymous.status_code == 200, describe_response(anonymous)
    assert with_token.status_code == 200, describe_response(with_token)
    assert with_token.json() == anonymous.json(), describe_response(with_token)
