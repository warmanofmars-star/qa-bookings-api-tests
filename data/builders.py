"""Тестовые данные для бронирований.

Почему номер и даты не случайные (BR-04): активные брони одного номера
не должны пересекаться по датам, иначе сервер отвечает 409. Со случайными
номером и датами два теста рано или поздно попадут в один номер на
пересекающиеся даты и упадут без дефекта в приложении.

Поэтому каждая бронь получает свой слот (номер + окно дат):
- базовая дата выбирается случайно один раз за прогон, далеко в будущем
  (сегодня + 1000…3000 дней), так что разные прогоны почти никогда
  не попадают на одни и те же даты;
- номера идут по кругу 1…30 (все standard: 80 за ночь, до 2 гостей);
- после каждого полного круга номеров окно сдвигается на 32 дня.

Внутри одного прогона два слота либо в разных номерах, либо в окнах,
которые не пересекаются: бронь до 32 ночей (с запасом больше лимита
BR-02 в 30 ночей) заканчивается не позже начала следующего окна.
"""

import itertools
import random
import uuid
from datetime import date, timedelta

ROOMS = range(1, 31)  # номера 1…30 — категория standard
WINDOW_DAYS = 32  # шаг окна дат: больше максимума в 30 ночей

# Один раз за прогон: случайная база и сквозной счётчик слотов.
_BASE_DATE = date.today() + timedelta(days=random.randint(1000, 3000))
_slot_numbers = itertools.count()


def next_slot(nights=2):
    """Свободный слот: (roomNumber, checkIn, checkOut) в формате ISO.

    Слоты внутри прогона никогда не пересекаются (см. докстринг модуля).
    """
    assert 0 <= nights <= WINDOW_DAYS, (
        f"nights={nights} does not fit into a {WINDOW_DAYS}-day window"
    )
    number = next(_slot_numbers)
    room_round, room_index = divmod(number, len(ROOMS))
    check_in = _BASE_DATE + timedelta(days=room_round * WINDOW_DAYS)
    check_out = check_in + timedelta(days=nights)
    return ROOMS[room_index], check_in.isoformat(), check_out.isoformat()


def booking_payload(nights=2):
    """Правильное тело для POST /api/bookings на свободный слот."""
    room_number, check_in, check_out = next_slot(nights)
    unique = uuid.uuid4().hex[:8]
    return {
        "name": f"Autotest {unique}",
        "email": f"autotest.{unique}@autotest.qa",
        "roomNumber": room_number,
        "checkIn": check_in,
        "checkOut": check_out,
        "guests": 1,
    }
