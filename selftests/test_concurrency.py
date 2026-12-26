"""Одновременные запросы (utils/concurrency.py): без стенда и внешней сети.

Отправка проверяется на сервере 127.0.0.1 (selftests/fakes.py), счёт раундов —
на готовых ответах с заданным временем.
"""

import threading
from pathlib import Path

import pytest
import requests

from api.http_client import Call
from selftests.fakes import local_server, response
from tests import known_defects
from tests.test_bookings_db import assert_document
from utils import concurrency
from utils.concurrency import (
    MS,
    ROUNDS,
    ROUNDS_VARIABLE,
    ConcurrencyNotMeasured,
    Reply,
    Round,
    assert_one_winner,
    counted_rounds,
    overlapped,
    required_rounds,
    run_together,
)

PATH = "/api/bookings"


@pytest.fixture(autouse=True)
def default_rounds(monkeypatch):
    """Число раундов по умолчанию, даже если в окружении задано другое."""
    monkeypatch.delenv(ROUNDS_VARIABLE, raising=False)


@pytest.fixture
def server():
    with local_server() as running:
        yield running


def call(server, log=None, **order):
    """Запрос к серверу; log собирает, что и в каком потоке сделано с ответом."""
    log = [] if log is None else log

    def note(what):
        return lambda answer: log.append((what, answer.json(), threading.current_thread()))

    return Call("POST", server.url + PATH, {"json": order}, note("check"), note("register"))


def reply(sent, received, status=201, body=None, method="POST", path=PATH):
    """Готовый ответ; время — в миллисекундах."""
    answer = response(status, body or {}, method=method, path=path)
    return Reply(None, answer.request, sent * MS, received * MS, response=answer)


# --- Отправка -------------------------------------------------------------------------


def test_replies_keep_the_order_of_calls(server):
    # Первый запрос отвечает последним.
    calls = [call(server, delay=0.15 - 0.07 * n, body={"n": n}) for n in range(3)]

    replies = run_together(calls)

    assert [item.response.json()["n"] for item in replies] == [0, 1, 2]
    assert replies[0].received > replies[1].received > replies[2].received
    assert overlapped(replies)


def test_every_request_has_its_own_warm_connection(server):
    run_together([call(server, delay=0.05) for _ in range(2)])

    warmed = [port for method, path, port in server.seen if (method, path) == ("GET", "/health")]
    used = [port for method, _, port in server.seen if method == "POST"]
    assert len(set(warmed)) == 2
    assert sorted(used) == sorted(warmed)


def test_answers_are_handled_in_main_thread_registration_first(server):
    log = []

    run_together([call(server, log, body={"n": n}) for n in range(2)])

    assert [(what, body["n"]) for what, body, _ in log] == [
        ("register", 0),
        ("register", 1),
        ("check", 0),
        ("check", 1),
    ]
    assert {thread for *_, thread in log} == {threading.main_thread()}


@pytest.mark.parametrize("broken", [0, 1])
def test_thread_exception_is_raised_and_other_answer_is_registered(server, broken):
    log = []
    calls = [call(server, log, drop=n == broken, body={"n": n}) for n in range(2)]

    with pytest.raises(requests.ConnectionError) as caught:
        run_together(calls)

    assert [(what, body["n"]) for what, body, _ in log] == [("register", 1 - broken)]
    [note] = caught.value.__notes__
    assert note.startswith(f"Concurrent request {broken + 1} (POST {server.url}{PATH}): ")


def test_missing_thread_breaks_the_barrier_instead_of_hanging(server, monkeypatch):
    # Барьер ждёт на одного больше, чем есть потоков: как если бы поток не запустился.
    barrier = threading.Barrier
    monkeypatch.setattr(
        concurrency.threading, "Barrier", lambda parties, timeout: barrier(parties + 1, None, 0.05)
    )

    with pytest.raises(threading.BrokenBarrierError):
        run_together([call(server), call(server)])

    assert not [seen for seen in server.seen if seen[0] == "POST"]


# --- Засчитанные раунды -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("times", "expected"),
    [
        ([(0, 10), (1, 11)], True),
        ([(3, 9), (0, 4)], True),
        ([(0, 5), (6, 11)], False),
        ([(6, 11), (0, 5)], False),
        ([(0, 5), (5, 10)], False),
        ([(0, 5), (1, 9), (6, 8)], False),
    ],
    ids=["overlap", "reverse-order", "one-by-one", "one-by-one-reversed", "touching", "third-late"],
)
def test_round_counts_only_if_last_request_left_before_first_answer(times, expected):
    assert overlapped([reply(*pair) for pair in times]) is expected


@pytest.fixture
def play(monkeypatch):
    """counted_rounds на заданных исходах: True — раунд пересёкся. Возвращает (раунды, попытки)."""

    def run(outcomes, **options):
        outcomes = iter(outcomes)
        attempts, played = [], []

        def fake_run(calls, title):
            return [reply(0, 5), reply(1 if next(outcomes) else 6, 11)]

        def prepare():
            attempts.append(len(attempts) + 1)
            return [], attempts[-1]

        monkeypatch.setattr(concurrency, "run_together", fake_run)
        run.attempts, run.played = attempts, played
        for item in counted_rounds(prepare, **options):
            played.append((item.number, item.attempt, item.data))
        return played, len(attempts)

    return run


def test_uncounted_rounds_are_repeated_with_new_data(play):
    played, attempts = play([True, False, False, True, True], rounds=3)

    # (номер раунда, попытка, данные): данные у каждой попытки свои.
    assert played == [(1, 1, 1), (2, 4, 4), (3, 5, 5)]
    assert attempts == 5


def test_no_extra_rounds_after_the_last_one(play):
    assert play([True] * 20, rounds=5) == ([(n, n, n) for n in range(1, 6)], 5)


def test_exhausted_attempts_are_a_measurement_error(play):
    with pytest.raises(ConcurrencyNotMeasured) as caught:
        play([True, True, True, True] + [False] * 20, rounds=5)

    assert not isinstance(caught.value, AssertionError)
    assert "overlapped in 4 of 5 required rounds after 15 attempts" in str(caught.value)
    assert (len(play.played), len(play.attempts)) == (4, 15)


def test_default_number_of_rounds(play):
    assert required_rounds() == ROUNDS == 20
    played, attempts = play([True] * 100)
    assert (len(played), attempts) == (20, 20)


def test_number_of_rounds_from_environment(play, monkeypatch):
    # Предел попыток растёт вместе с числом раундов: 3 попытки на раунд.
    monkeypatch.setenv(ROUNDS_VARIABLE, "100")
    assert len(play([True] * 200)[0]) == 100
    with pytest.raises(ConcurrencyNotMeasured, match="in 0 of 100 .* after 300 attempts"):
        play([False] * 400)


@pytest.mark.parametrize("value", ["", "0", "-5", "2.5", "many", "1_0"])
def test_wrong_number_of_rounds_is_an_error(monkeypatch, value):
    monkeypatch.setenv(ROUNDS_VARIABLE, value)
    with pytest.raises(ValueError) as caught:
        required_rounds()
    assert f"CONCURRENCY_ROUNDS={value!r}: expected a whole number" in str(caught.value)


def test_wrong_number_of_rounds_stops_the_run_before_tests(pytester, monkeypatch):
    # Настоящий tests/conftest.py: ошибка одна, до сборки тестов и обращения к стенду.
    monkeypatch.setenv(ROUNDS_VARIABLE, "many")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parent.parent))
    pytester.makepyfile("def test_x(): pass")
    result = pytester.runpytest_subprocess("-p", "tests.conftest")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["ERROR: CONCURRENCY_ROUNDS='many': expected a whole number*"])


# --- Итог раунда --------------------------------------------------------------------------


def error(code):
    return {"error": {"code": code, "message": "text", "details": []}}


def played(*answers, method="POST", path=PATH):
    """Раунд 1 с ответами (статус, код ошибки)."""
    replies = [
        reply(n, 10 + n, status, error(code) if code else {}, method, path)
        for n, (status, code) in enumerate(answers)
    ]
    return Round(1, 5, 1, replies, None)


@pytest.mark.parametrize("order", [1, -1], ids=["first-wins", "second-wins"])
def test_one_winner_passes_in_any_order(order):
    answers = [(201, None), (409, "BOOKING_OVERLAP")][::order]
    assert_one_winner(played(*answers), "201", "409 BOOKING_OVERLAP", "one", "one")


@pytest.mark.parametrize(
    ("answers", "found"),
    [
        ([(201, None), (201, None)], "one"),
        ([(409, "BOOKING_OVERLAP")] * 2, "one"),
        ([(201, None), (409, "NOT_FOUND")], "one"),
        ([(201, None), (500, None)], "one"),
        ([(201, None), (409, "BOOKING_OVERLAP")], "two"),
    ],
    ids=["two-winners", "no-winner", "other-code", "no-code", "wrong-state"],
)
def test_broken_rule_fails_with_answers_and_state(answers, found):
    with pytest.raises(AssertionError) as caught:
        assert_one_winner(played(*answers), "201", "409 BOOKING_OVERLAP", "one", found, "ids")

    text = str(caught.value)
    assert text.startswith("Round 1 of 5 (attempt 1): ")
    codes = []
    for status, code in answers:
        codes.append("201" if status == 201 else f"{status} {code or '(no error.code)'}")
    assert f"got {' and '.join(codes)}\n" in text
    assert f"  On the server: expected one, found {found} (ids)\n" in text
    assert "answered at +10.00 ms" in text


# --- Шаблоны настоящих записей #34 – #37 (tests/known_defects.yaml) ---------------------

SLOT, SLOTS = "1 active booking(s) in the slot", "2 active booking(s) in the slot"
USER, USERS = "1 user(s) with this e-mail", "2 user(s) with this e-mail"
CONFIRMED = "status confirmed"


def failure(answers, winner, loser, expected, found):
    with pytest.raises(AssertionError) as caught:
        assert_one_winner(played(*answers), winner, loser, expected, found, "details")
    return str(caught.value)


def matching(text):
    """Номера записей #34 – #37, чей match узнал текст."""
    entries = [defect for defect in known_defects.load_registry() if 34 <= defect.issue <= 37]
    assert [entry.issue for entry in entries] == [34, 35, 36, 37]
    return [entry.issue for entry in entries if entry.matches(text)]


OK, CREATED = (200, None), (201, None)
OVERLAP, EMAIL = "409 BOOKING_OVERLAP", "409 EMAIL_ALREADY_REGISTERED"
STATUS = "409 INVALID_STATUS_TRANSITION"


@pytest.mark.parametrize(
    ("issue", "args"),
    [
        (34, ([CREATED, CREATED], "201", OVERLAP, SLOT, SLOTS)),
        (34, ([OK, OK], "200", OVERLAP, SLOT, SLOTS)),
        (35, ([CREATED, CREATED], "201", EMAIL, USER, USERS)),
        (36, ([OK, OK], "200", STATUS, CONFIRMED, CONFIRMED)),
    ],
    ids=["34-post", "34-patch-put", "35", "36"],
)
def test_entry_matches_only_its_defect(issue, args):
    assert matching(failure(*args)) == [issue]


@pytest.mark.parametrize(
    "args",
    [
        ([CREATED, (409, "NOT_FOUND")], "201", OVERLAP, SLOT, SLOT),
        ([CREATED, (500, "INTERNAL_ERROR")], "201", OVERLAP, SLOT, SLOTS),
        ([CREATED, (409, "BOOKING_OVERLAP")], "201", OVERLAP, SLOT, SLOTS),
        ([CREATED, CREATED], "201", OVERLAP, SLOT, SLOT),
        ([OK, OK], "201", OVERLAP, SLOT, SLOTS),
        ([(409, "BOOKING_OVERLAP")] * 2, "200", OVERLAP, SLOT, "0 active booking(s) in the slot"),
        ([CREATED, (409, "BOOKING_OVERLAP")], "201", EMAIL, USER, USER),
        ([CREATED, (500, "INTERNAL_ERROR")], "201", EMAIL, USER, USERS),
        ([CREATED, CREATED], "201", EMAIL, USER, USER),
        ([OK, (409, "BOOKING_CANCELLED")], "200", STATUS, CONFIRMED, CONFIRMED),
        ([OK, (500, None)], "200", STATUS, CONFIRMED, CONFIRMED),
        ([OK, OK], "200", STATUS, CONFIRMED, "status pending"),
    ],
    ids=[
        "34-other-code",
        "34-500",
        "34-right-answers-two-bookings",
        "34-one-booking",
        "34-other-success-code",
        "34-no-winner",
        "35-other-code",
        "35-500",
        "35-one-user",
        "36-other-code",
        "36-500",
        "36-other-status",
    ],
)
def test_other_failure_matches_no_entry(args):
    assert matching(failure(*args)) == []


def test_measurement_error_matches_no_entry(play):
    with pytest.raises(ConcurrencyNotMeasured) as caught:
        play([False] * 60)
    assert matching(str(caught.value)) == []


BOOKING = "a" * 24
MOVED = f"Booking {BOOKING} moved to room 9 by PATCH: filter roomNumber=9 found"
POST = f"POST http://api:3000{PATH}"


def document_failure(request="PATCH roomNumber", changes=None, **stored):
    """Текст настоящей проверки документа: ждали roomNumber 31, в базе — stored."""
    before = {"_id": BOOKING, "roomNumber": 1, "guests": 1, "notes": "a"}
    changes = changes or {"roomNumber": 31}

    class Database:
        def find_by_id(self, booking_id):
            return {**before, **changes, **stored}

    with pytest.raises(AssertionError) as caught:
        assert_document(Database(), before, changes, request)
    return str(caught.value)


@pytest.mark.parametrize(
    "text",
    [
        document_failure(roomNumber="31"),
        document_failure("PATCH guests", {"guests": 2}, guests="2"),
        f"Expected status 409.\n{POST} -> 201\nBody: {{}}\nassert 201 == 409",
        f"{MOVED} 0 booking(s) []\nassert [] == [('{BOOKING}', 9)]",
    ],
    ids=["room-type", "guests-type", "overlap", "filter"],
)
def test_entry_37_matches_its_failures(text):
    assert matching(text) == [37]


@pytest.mark.parametrize(
    "text",
    [
        document_failure(roomNumber="32"),
        document_failure(roomNumber=1),
        document_failure(roomNumber=31.0),
        document_failure(roomNumber="31", notes=""),
        document_failure(roomNumber="31", unexpected=1),
        document_failure("PATCH guests", {"guests": 2}, guests="3"),
        document_failure("PATCH guests", {"guests": 2}, guests="2", roomNumber="1"),
        f"Expected status 409.\n{POST} -> 500\nBody: {{}}",
        f"Expected error.code 'BOOKING_OVERLAP', got 'NOT_FOUND'.\n{POST} -> 409\nBody: {{}}",
        f"Cannot move the booking: {POST} -> 201",
        f"{MOVED} 1 booking(s) [('{'b' * 24}', 9)]",
    ],
    ids=[
        "other-number",
        "not-changed",
        "float",
        "second-field",
        "extra-field",
        "guests-other-number",
        "guests-and-room",
        "500",
        "other-code",
        "preparation",
        "other-booking",
    ],
)
def test_entry_37_does_not_match_other_failures(text):
    assert matching(text) == []
