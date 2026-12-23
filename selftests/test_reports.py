"""Ожидание отчёта (api/reports_api.py) и разбор CSV (utils/report_csv.py): без стенда.

Часы и пауза подменены: ожидание идёт по поддельному времени, реальных пауз нет.
Тесты CSV показывают, что сверка ловит сдвинутый столбец, чужую и потерянную строку.
"""

import pytest

from api.reports_api import ReportWaitError, wait_until_ready
from selftests.fakes import response
from utils.report_csv import (
    HEADER,
    ExpectedRow,
    assert_absent,
    assert_row,
    parse_report,
    report_text,
)

REPORT_ID = "c" * 24


class FakeTime:
    """Поддельные часы: sleep только сдвигает время и запоминает паузы."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def status_body(status):
    body = {
        "id": REPORT_ID,
        "type": "bookings",
        "format": "csv",
        "status": status,
        "filters": {},
        "rows": 0,
        "createdAt": "2026-12-23T10:00:00.000Z",
    }
    if status == "ready":
        body.update(readyAt="2026-12-23T10:00:03.000Z", downloadUrl=f"/api/reports/{REPORT_ID}")
    return body


def poller(statuses, status_code=200):
    """get_status: отдаёт статусы по очереди, последний повторяет."""
    calls = []

    def get_status(report_id):
        calls.append(report_id)
        status = statuses[min(len(calls), len(statuses)) - 1]
        return response(status_code, status_body(status), path=f"/api/reports/{report_id}")

    get_status.calls = calls
    return get_status


def wait(statuses, fake, status_code=200, **kwargs):
    get_status = poller(statuses, status_code)
    body = wait_until_ready(get_status, REPORT_ID, clock=fake.clock, sleep=fake.sleep, **kwargs)
    return body, get_status.calls


# --- Ожидание ---------------------------------------------------------------------------


def test_ready_at_once_does_not_sleep():
    fake = FakeTime()
    body, calls = wait(["ready"], fake)
    assert body["status"] == "ready"
    assert calls == [REPORT_ID]
    assert fake.sleeps == []


def test_polls_every_interval_until_ready():
    fake = FakeTime()
    body, calls = wait(["processing"] * 6 + ["ready"], fake)
    assert body["status"] == "ready"
    assert len(calls) == 7
    assert fake.sleeps == [0.5] * 6


def test_timeout_names_id_status_and_time():
    fake = FakeTime()
    with pytest.raises(ReportWaitError) as error:
        wait(["processing"], fake)
    text = str(error.value)
    assert REPORT_ID in text
    assert "last status 'processing'" in text
    assert "not ready after 30.0 s (timeout 30 s" in text
    # 61 запрос: в 0, 0.5, …, 30 с; дольше таймаута не ждём.
    assert sum(fake.sleeps) == 30
    assert len(fake.sleeps) == 60


def test_last_sleep_is_cut_to_the_deadline():
    fake = FakeTime()
    with pytest.raises(ReportWaitError):
        wait(["processing"], fake, timeout=1.2)
    assert fake.sleeps == [0.5, 0.5, pytest.approx(0.2)]
    assert fake.now == pytest.approx(1.2)


def test_failed_report_stops_waiting():
    fake = FakeTime()
    with pytest.raises(ReportWaitError) as error:
        wait(["processing", "processing", "failed"], fake)
    text = str(error.value)
    assert REPORT_ID in text and "status 'failed' after 1.0 s" in text
    assert len(fake.sleeps) == 2


def test_error_response_stops_waiting():
    fake = FakeTime()
    with pytest.raises(ReportWaitError) as error:
        wait(["processing"], fake, status_code=404)
    assert f"Cannot poll report {REPORT_ID}" in str(error.value)
    assert "-> 404" in str(error.value)
    assert fake.sleeps == []


# --- Разбор CSV -------------------------------------------------------------------------

ROW = ExpectedRow(
    id="d" * 24,
    name='Comma, "Q" Ёлкина',
    email="guest@example.com",
    room_number=31,
    check_in="2030-01-01",
    check_out="2030-01-04",
    guests=2,
    status="confirmed",
)
GOOD_LINE = (
    f'{"d" * 24},"Comma, ""Q"" Ёлкина",guest@example.com,31,2030-01-01,2030-01-04,2,confirmed,3,420'
)
OTHER_LINE = f"{'e' * 24},Mark Guest,mark@example.com,5,2030-02-01,2030-02-03,1,pending,2,160"


def csv_text(*lines):
    return "\r\n".join([",".join(HEADER), *lines]) + "\r\n"


def test_header_comes_from_openapi():
    assert HEADER == [
        "id",
        "name",
        "email",
        "roomNumber",
        "checkIn",
        "checkOut",
        "guests",
        "status",
        "nights",
        "totalPrice",
    ]


def test_quoted_name_is_read_as_is():
    report = parse_report(csv_text(GOOD_LINE, OTHER_LINE))
    assert len(report.rows) == 2
    assert report.rows[0]["name"] == ROW.name
    assert_row(report, ROW)


def test_price_is_compared_as_number():
    report = parse_report(csv_text(GOOD_LINE.replace(",420", ",420.00")))
    assert_row(report, ROW)


def test_text_is_decoded_by_charset_and_bom_is_dropped():
    fake = response(200)
    fake._content = "\ufeffid,name\r\n1,Ёлкина\r\n".encode()
    fake.headers["Content-Type"] = "text/csv; charset=utf-8"
    assert report_text(fake) == "id,name\r\n1,Ёлкина\r\n"


def test_wrong_number_of_columns_is_caught():
    with pytest.raises(AssertionError) as error:
        parse_report(csv_text(GOOD_LINE, OTHER_LINE + ",extra"))
    text = str(error.value)
    assert "wrong number of columns (1)" in text and "data row 2: 11 values" in text


def test_blank_line_inside_is_caught():
    with pytest.raises(AssertionError, match="data row 2: 0 values"):
        parse_report(csv_text(GOOD_LINE, "", OTHER_LINE))


def test_shifted_column_is_caught():
    # email и roomNumber поменялись местами: число столбцов то же, значения не на месте.
    shifted = GOOD_LINE.replace("guest@example.com,31", "31,guest@example.com")
    with pytest.raises(AssertionError) as error:
        assert_row(parse_report(csv_text(shifted)), ROW)
    text = str(error.value)
    assert "email: expected 'guest@example.com', got '31'" in text
    assert "roomNumber: expected '31', got 'guest@example.com'" in text


def test_foreign_row_is_caught():
    report = parse_report(csv_text(GOOD_LINE, OTHER_LINE))
    with pytest.raises(AssertionError, match=r"must not be in the report \(BR-08\)"):
        assert_absent(report, "e" * 24, "BR-08")


def test_lost_row_is_caught():
    report = parse_report(csv_text(OTHER_LINE))
    with pytest.raises(AssertionError, match=r"is in the report 0 time\(s\), expected once"):
        assert_row(report, ROW)


def test_duplicated_row_is_caught():
    report = parse_report(csv_text(GOOD_LINE, GOOD_LINE))
    with pytest.raises(AssertionError, match=r"2 time\(s\)"):
        assert_row(report, ROW)
