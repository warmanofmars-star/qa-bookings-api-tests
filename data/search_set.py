"""План набора броней для тестов поиска (§6): что создать и в каком порядке.

Все брони — в одном окне сетки (rooms_slot по всем номерам плана), checkIn —
смещение day от начала окна. Брони одного номера в окне не пересекаются,
поэтому создание не даёт 409 (BR-04).

Значения для сортировок уникальны: checkIn (day), totalPrice (nights × цена
категории), имя (первая буква). Имена начинаются с заглавной латинской буквы
или с кириллицы: порядок одинаков и побайтно, и без учёта регистра, и по
алфавиту — открытый вопрос о сравнении имён (COVERAGE.md) ответ не меняет.
Порядок создания, checkIn и имён намеренно разный.
"""

from dataclasses import dataclass
from datetime import date

from data.builders import window_period
from data.rooms import expected_price
from utils.search_model import SearchBooking


@dataclass(frozen=True)
class PlannedBooking:
    owner: str  # anna / mark
    status: str  # итоговый: confirmed ставит admin, cancelled — владелец
    room: int
    day: int  # смещение checkIn от начала окна
    nights: int
    first_name: str
    suffix: str = ""  # сразу после метки: спецсимволы для поиска по name


# В порядке создания. Цены: standard 80, deluxe 140, suite 260 за ночь (§3).
PLAN = (
    PlannedBooking("anna", "confirmed", 7, 6, 3, "Echo", "xQ"),  # 240
    PlannedBooking("anna", "pending", 35, 10, 3, "Bravo", ".Q"),  # 420
    PlannedBooking("anna", "pending", 7, 3, 1, "Juliet"),  # 80
    PlannedBooking("anna", "confirmed", 47, 0, 2, "Delta", "*Q"),  # 520
    PlannedBooking("mark", "cancelled", 20, 7, 5, "Жуков"),  # 400
    PlannedBooking("mark", "confirmed", 7, 4, 2, "Alpha", "Q"),  # 160
    PlannedBooking("mark", "pending", 26, 11, 6, "Golf"),  # 480
    PlannedBooking("anna", "cancelled", 33, 2, 1, "Hotel", "(Q"),  # 140
    PlannedBooking("anna", "cancelled", 7, 9, 4, "Charlie"),  # 320
    PlannedBooking("anna", "pending", 48, 5, 1, "India"),  # 260
    PlannedBooking("mark", "pending", 40, 1, 2, "Foxtrot"),  # 280
)

# Номер с несколькими бронями разных владельцев и статусов: фильтр roomNumber.
ROOM = 7
# Границы дат для фильтров и pairwise: checkIn этих броней (индексы в PLAN).
# Между ними — все четыре брони номера ROOM, в том числе на самих границах.
FROM_INDEX = 2  # Juliet, day 3
TO_INDEX = 8  # Charlie, day 9


def booking_name(planned, tag):
    """Имя брони: первое слово, метка, суффикс."""
    return f"{planned.first_name} {tag}{planned.suffix}"


def planned_set(tag, window_start=date(2030, 1, 1)):
    """Набор по плану без стенда: id — plan00, plan01, … (для selftests и подбора таблицы)."""
    bookings = []
    for created, planned in enumerate(PLAN):
        check_in, _ = window_period(window_start, planned.day, planned.day + planned.nights)
        bookings.append(
            SearchBooking(
                id=f"plan{created:02d}",
                name=booking_name(planned, tag),
                owner=planned.owner,
                status=planned.status,
                room_number=planned.room,
                check_in=check_in,
                total_price=expected_price(planned.room, planned.nights),
                created=created,
            )
        )
    return tuple(bookings)
