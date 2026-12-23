"""Номера гостиницы по категориям — REQUIREMENTS.md, §3.

Ожидания по цене и вместимости берём отсюда, а не из GET /api/rooms:
иначе тест сравнивал бы сервер с самим собой.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    name: str
    rooms: range
    capacity: int  # гостей, не больше
    price_per_night: int  # $ за ночь


# REQUIREMENTS.md §3: номера, категория, вместимость, цена за ночь.
CATEGORIES = {
    "standard": Category("standard", range(1, 31), capacity=2, price_per_night=80),
    "deluxe": Category("deluxe", range(31, 46), capacity=3, price_per_night=140),
    "suite": Category("suite", range(46, 51), capacity=4, price_per_night=260),
}


# Все номера гостиницы по возрастанию: 1…50.
ALL_ROOMS = sorted(number for category in CATEGORIES.values() for number in category.rooms)


def room_fields(room_number):
    """Поля номера по §3: category, capacity, pricePerNight."""
    category = category_of(room_number)
    return {
        "category": category.name,
        "capacity": category.capacity,
        "pricePerNight": category.price_per_night,
    }


def rooms_matching(category=None, min_capacity=None, max_price=None):
    """Номера по возрастанию, подходящие под все заданные условия (И); None — без условия."""
    return [
        number
        for number in ALL_ROOMS
        if (category is None or category_of(number).name == category)
        and (min_capacity is None or category_of(number).capacity >= min_capacity)
        and (max_price is None or category_of(number).price_per_night <= max_price)
    ]


def category_of(room_number):
    """Категория номера; номера вне 1…50 — ошибка теста."""
    for category in CATEGORIES.values():
        if room_number in category.rooms:
            return category
    raise ValueError(f"Room {room_number} does not exist (REQUIREMENTS §3: 1…50)")


def expected_price(room_number, nights):
    """BR-05: totalPrice = nights × цена за ночь категории номера."""
    return nights * category_of(room_number).price_per_night
