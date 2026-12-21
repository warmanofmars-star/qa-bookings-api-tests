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
"""

import random
import uuid
from datetime import date, timedelta

ROOMS = range(1, 31)  # номера 1…30 — категория standard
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


def window_period(window_start, first_day, last_day):
    """Период [первый день, последний день) по смещениям от начала окна: (checkIn, checkOut) ISO."""
    assert 0 <= first_day <= last_day <= WINDOW_DAYS, (
        f"[{first_day}, {last_day}) is outside the {WINDOW_DAYS}-day window"
    )
    check_in = window_start + timedelta(days=first_day)
    check_out = window_start + timedelta(days=last_day)
    return check_in.isoformat(), check_out.isoformat()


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
