"""CSV отчёта (§7): разбор модулем csv и сверка строк с ожидаемыми бронями."""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date

from data.rooms import expected_price
from utils.contract import SPEC, describe_response


def _spec_header():
    """Столбцы из описания GET /api/reports/{id}/download в openapi.yaml."""
    description = SPEC["paths"]["/api/reports/{id}/download"]["get"]["description"]
    found = re.search(r"header `([^`]+)`", description)
    assert found, f"No CSV header in openapi.yaml description: {description!r}"
    return found.group(1).split(",")


HEADER = _spec_header()


@dataclass(frozen=True)
class ReportCsv:
    header: list
    rows: list  # словари столбец → значение, в порядке файла
    lines: list  # исходные строки (список значений) — для сообщений

    def rows_with_id(self, booking_id):
        return [row for row in self.rows if row.get("id") == booking_id]

    def ids(self):
        return [row.get("id") for row in self.rows]


def report_text(response):
    """Текст CSV: кодировка из Content-Type (по умолчанию UTF-8), BOM не входит в текст."""
    content_type = response.headers.get("Content-Type", "")
    found = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
    encoding = found.group(1).lower() if found else "utf-8"
    if encoding.replace("-", "") == "utf8":
        encoding = "utf-8-sig"  # BOM — открытый вопрос, на сверку не влияет
    try:
        return response.content.decode(encoding)
    except (LookupError, UnicodeDecodeError) as error:
        raise AssertionError(
            f"CSV cannot be decoded as {encoding}: {error}\n{describe_response(response)}"
        ) from None


def parse_report(text):
    """Разбор CSV: первая строка — заголовок; в каждой строке столько же значений.

    Пустая строка в середине файла — тоже строка с неверным числом столбцов.
    """
    lines = list(csv.reader(io.StringIO(text, newline="")))
    assert lines, "CSV is empty: no header"
    header, *data = lines
    wrong = [
        f"  data row {number}: {len(values)} values instead of {len(header)}: {values}"
        for number, values in enumerate(data, 1)
        if len(values) != len(header)
    ]
    assert not wrong, f"CSV rows with a wrong number of columns ({len(wrong)}):\n" + "\n".join(
        wrong
    )
    rows = [dict(zip(header, values, strict=True)) for values in data]
    return ReportCsv(header, rows, data)


@dataclass(frozen=True)
class ExpectedRow:
    """Что тест отправил при создании брони и что из этого следует по требованиям."""

    id: str
    name: str
    email: str
    room_number: int
    check_in: str
    check_out: str
    guests: int
    status: str

    @property
    def nights(self):
        return (date.fromisoformat(self.check_out) - date.fromisoformat(self.check_in)).days

    @property
    def total_price(self):
        return expected_price(self.room_number, self.nights)  # BR-05, таблица §3

    def values(self):
        """Ожидаемые значения столбцов как текст CSV; totalPrice — числом."""
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "roomNumber": str(self.room_number),
            "checkIn": self.check_in,
            "checkOut": self.check_out,
            "guests": str(self.guests),
            "status": self.status,
            "nights": str(self.nights),
            "totalPrice": self.total_price,
        }


def _same_price(expected, actual):
    try:
        return float(actual) == expected
    except (TypeError, ValueError):
        return False


def row_problems(expected, row):
    """Расхождения строки CSV с ожидаемой бронью: по одной строке на столбец."""
    problems = []
    for column, value in expected.values().items():
        actual = row.get(column)
        same = _same_price(value, actual) if column == "totalPrice" else actual == value
        if not same:
            problems.append(f"  {column}: expected {value!r}, got {actual!r}")
    return problems


def assert_row(report, expected, where=""):
    """Строка брони есть ровно одна и совпадает по всем столбцам."""
    rows = report.rows_with_id(expected.id)
    assert len(rows) == 1, (
        f"Booking {expected.id} ({expected.name!r}) is in the report {len(rows)} time(s), "
        f"expected once{where}"
    )
    problems = row_problems(expected, rows[0])
    assert not problems, (
        f"CSV row of booking {expected.id} differs from the booking:\n"
        + "\n".join(problems)
        + f"\n  row: {report.lines[report.rows.index(rows[0])]}{where}"
    )


def assert_absent(report, booking_id, why, where=""):
    """Брони нет в отчёте; why — почему её не должно быть (правило)."""
    rows = report.rows_with_id(booking_id)
    assert not rows, (
        f"Booking {booking_id} must not be in the report ({why}), "
        f"but it is: {[report.lines[report.rows.index(row)] for row in rows]}{where}"
    )
