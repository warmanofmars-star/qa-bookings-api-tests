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


def category_of(room_number):
    """Категория номера; номера вне 1…50 — ошибка теста."""
    for category in CATEGORIES.values():
        if room_number in category.rooms:
            return category
    raise ValueError(f"Room {room_number} does not exist (REQUIREMENTS §3: 1…50)")


def expected_price(room_number, nights):
    """BR-05: totalPrice = nights × цена за ночь категории номера."""
    return nights * category_of(room_number).price_per_night
