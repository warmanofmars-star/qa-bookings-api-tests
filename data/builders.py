"""Тестовые данные для бронирований.

Почему номер и даты не случайные (BR-04): активные брони одного номера
не должны пересекаться по датам, иначе сервер отвечает 409. Со случайными
номером и датами два теста рано или поздно попадут в один номер на
пересекающиеся даты и упадут без дефекта в приложении.

Как устроено: сетка «окно дат × номер».
- Базовая дата выбирается случайно один раз за прогон, далеко в будущем
  (сегодня + 1000…3000 дней), так что разные прогоны почти никогда
  не попадают на одни и те же даты.
- Ряд сетки — окно дат длиной 32 дня (с запасом больше лимита BR-02
  в 30 ночей); ряд k начинается с базы + 32·k дней.
- В ряду 30 ячеек — номера 1…30 (все standard: 80 за ночь, до 2 гостей).
- Ячейки выдаются по порядку и только один раз за прогон:
  ряд 0 номер 1, ряд 0 номер 2, …, ряд 0 номер 30, ряд 1 номер 1, …

Кто берёт ячейки:
- next_slot — одну ячейку на одну бронь (обычные тесты);
- reserve_window — N соседних ячеек одного ряда: тест BR-04 получает
  окно целиком в N номерах и сам ставит в нём брони с намеренными
  конфликтами. Если в текущем ряду осталось меньше N номеров, остаток
  ряда пропускается и окно берётся в начале следующего ряда.

Почему внутри прогона нет случайных пересечений: у двух разных ячеек
либо разные номера, либо разные ряды, а окна разных рядов не пересекаются —
бронь внутри окна (не больше 32 ночей от его начала) заканчивается
не позже начала следующего окна. Пересечения возможны только внутри одной
ячейки, то есть только те, что тест создал намеренно.

Слоты в конкретном номере (room_slot, rooms_slot, category_slot) — та же
сетка, но ряды с отрицательными индексами: ряд −k начинается с базы − 32·k
дней, номер — любой из 1…50 (deluxe 31–45, suite 46–50 тоже). next_slot
и reserve_window берут только ряды ≥ 0, поэтому с ними пересечений нет.
У каждого номера свой счётчик рядов вниз: ячейка (ряд, номер) тоже выдаётся
один раз. Ряд −30 начинается не раньше чем через 40 дней: даты в будущем.
"""

import random
import uuid
from datetime import date, timedelta

from data.rooms import CATEGORIES, category_of

ROOMS = CATEGORIES["standard"].rooms  # номера 1…30 — категория standard
WINDOW_DAYS = 32  # длина окна дат: больше максимума в 30 ночей

# Один раз за прогон: случайная база сетки.
_BASE_DATE = date.today() + timedelta(days=random.randint(1000, 3000))


class _SlotGrid:
    """Выдаёт ячейки сетки «окно × номер» по порядку, каждую один раз."""

    def __init__(self):
        self._next_cell = 0  # сквозной номер следующей свободной ячейки

    def take(self, count):
        """count соседних номеров одного окна: (начало окна, [номера])."""
        row, column = divmod(self._next_cell, len(ROOMS))
        if column + count > len(ROOMS):
            # В текущем ряду не хватает номеров — берём следующий ряд целиком.
            row, column = row + 1, 0
        self._next_cell = row * len(ROOMS) + column + count
        window_start = _BASE_DATE + timedelta(days=row * WINDOW_DAYS)
        return window_start, list(ROOMS[column : column + count])


_grid = _SlotGrid()


class _RoomRows:
    """Ряды −1, −2, … для слотов в заданных номерах; ячейка — один раз."""

    MAX_ROWS = 30  # база ≥ сегодня + 1000 дней: ряд −30 ещё в будущем

    def __init__(self):
        self._used = {}  # номер → сколько отрицательных рядов уже выдано

    def used(self, room_number):
        return self._used.get(room_number, 0)

    def take(self, room_numbers):
        """Общий свободный ряд для всех номеров: начало окна."""
        for room_number in room_numbers:
            category_of(room_number)  # номер вне 1…50 — ошибка теста
        depth = max(self.used(room) for room in room_numbers) + 1
        assert depth <= self.MAX_ROWS, f"No free rows left for rooms {room_numbers}"
        for room_number in room_numbers:
            self._used[room_number] = depth
        return _BASE_DATE - timedelta(days=depth * WINDOW_DAYS)


_room_rows = _RoomRows()


def next_slot(nights=2):
    """Свободный слот: (roomNumber, checkIn, checkOut) в формате ISO.

    Слоты внутри прогона никогда не пересекаются (см. докстринг модуля).
    """
    assert 0 <= nights <= WINDOW_DAYS, (
        f"nights={nights} does not fit into a {WINDOW_DAYS}-day window"
    )
    window_start, (room_number,) = _grid.take(1)
    check_out = window_start + timedelta(days=nights)
    return room_number, window_start.isoformat(), check_out.isoformat()


def reserve_window(rooms=1):
    """Окно дат (32 дня) целиком в rooms разных номерах: (начало окна, [номера]).

    Ни один другой слот прогона не попадает в эти номера в этом окне,
    поэтому любые брони внутри окна конфликтуют только между собой.
    """
    assert 1 <= rooms <= len(ROOMS), f"rooms={rooms}: expected 1…{len(ROOMS)}"
    return _grid.take(rooms)


def rooms_slot(room_numbers, nights=2):
    """Одни даты, свободные сразу во всех номерах: (checkIn, checkOut) ISO.

    Нужен, чтобы перенести бронь в другой номер (PATCH / PUT) на те же даты.
    """
    assert 0 <= nights <= WINDOW_DAYS, (
        f"nights={nights} does not fit into a {WINDOW_DAYS}-day window"
    )
    window_start = _room_rows.take(list(room_numbers))
    return window_start.isoformat(), (window_start + timedelta(days=nights)).isoformat()


def room_slot(room_number, nights=2):
    """Свободный слот в заданном номере: (roomNumber, checkIn, checkOut) ISO."""
    return room_number, *rooms_slot([room_number], nights)


def category_slot(category, nights=2):
    """Свободный слот в номере категории; номера категории берутся по кругу."""
    rooms = CATEGORIES[category].rooms
    room_number = min(rooms, key=lambda room: (_room_rows.used(room), room))
    return room_slot(room_number, nights)


def category_rooms_slot(category, count=2, nights=2):
    """count номеров одной категории с общими свободными датами: ([номера], checkIn, checkOut)."""
    rooms = CATEGORIES[category].rooms
    chosen = sorted(sorted(rooms, key=lambda room: (_room_rows.used(room), room))[:count])
    assert len(chosen) == count, f"Category {category} has fewer than {count} rooms"
    return chosen, *rooms_slot(chosen, nights)


def window_period(window_start, first_day, last_day):
    """Период [первый день, последний день) по смещениям от начала окна: (checkIn, checkOut) ISO."""
    assert 0 <= first_day <= last_day <= WINDOW_DAYS, (
        f"[{first_day}, {last_day}) is outside the {WINDOW_DAYS}-day window"
    )
    check_in = window_start + timedelta(days=first_day)
    check_out = window_start + timedelta(days=last_day)
    return check_in.isoformat(), check_out.isoformat()


def shift_date(iso_date, days):
    """Дата ISO + days дней (ISO)."""
    return (date.fromisoformat(iso_date) + timedelta(days=days)).isoformat()


def booking_payload_at(room_number, check_in, check_out):
    """Правильное тело для POST /api/bookings с заданными номером и датами."""
    unique = uuid.uuid4().hex[:8]
    return {
        "name": f"Autotest {unique}",
        "email": f"autotest.{unique}@autotest.qa",
        "roomNumber": room_number,
        "checkIn": check_in,
        "checkOut": check_out,
        "guests": 1,
    }


def booking_payload(nights=2):
    """Правильное тело для POST /api/bookings на свободный слот."""
    return booking_payload_at(*next_slot(nights))


def replace_payload(booking, **changes):
    """Полное тело PUT из текущей брони; changes заменяют отдельные поля."""
    fields = ("name", "email", "roomNumber", "checkIn", "checkOut", "guests", "notes")
    return {**{field: booking[field] for field in fields}, **changes}


def user_payload(created_users, **changes):
    """Правильное тело POST /api/auth/register: e-mail с меткой теста из реестра."""
    unique = uuid.uuid4().hex[:8]
    body = {
        "email": created_users.email(),
        "password": f"Secret-{unique}",
        "name": f"Autotest User {unique}",
    }
    return {**body, **changes}
