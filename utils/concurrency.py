"""Одновременные запросы: несколько запросов уходят вместе, результат разбирается после.

run_together() отправляет каждый запрос из своего потока и своей requests.Session.
Соединения открыты заранее (GET /health), потоки стартуют по общему барьеру. В потоках
только отправка: регистрация созданных id, шаг отчёта Allure и проверка контракта
выполняются потом, в основном потоке, — у них общее состояние без блокировок.

Одновременность не гарантирована: планировщик мог задержать поток. Поэтому раунд
засчитан, только если последний запрос ушёл раньше, чем пришёл первый ответ.
counted_rounds() повторяет незасчитанные раунды, но не бесконечно: не набралось —
ConcurrencyNotMeasured, то есть ошибка замера, а не дефект сервера.

Гонка срабатывает не в каждом раунде, поэтому раундов много: по умолчанию ROUNDS,
другое число — переменная окружения CONCURRENCY_ROUNDS (docs/development.md).
"""

import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urljoin

import requests

from api import http_client

BARRIER_TIMEOUT = 5  # секунд: сколько поток ждёт остальных
ROUNDS = 20  # почему столько — docs/COVERAGE.md, раздел 6
ATTEMPTS_PER_ROUND = 3  # предел попыток: 60 на 20 раундов
ROUNDS_VARIABLE = "CONCURRENCY_ROUNDS"
MS = 1_000_000  # наносекунд в миллисекунде


class ConcurrencyNotMeasured(Exception):
    """Запросы не пересеклись нужное число раз: о поведении сервера сказать нечего."""


@dataclass
class Reply:
    """Итог одного запроса: ответ или исключение; время — в наносекундах от эпохи.

    sent — перед отправкой готового запроса, received — когда ответ прочитан.
    """

    call: http_client.Call
    request: requests.PreparedRequest
    sent: int = 0
    received: int = 0
    response: requests.Response | None = None
    error: Exception | None = None

    @property
    def outcome(self):
        """«201», «409 BOOKING_OVERLAP» или имя исключения."""
        if self.error is not None:
            return type(self.error).__name__
        status = str(self.response.status_code)
        if self.response.ok:
            return status
        try:
            return f"{status} {self.response.json()['error']['code']}"
        except (ValueError, KeyError, TypeError):
            return f"{status} (no error.code)"


def overlapped(replies):
    """Последний запрос ушёл раньше, чем пришёл первый ответ."""
    return max(reply.sent for reply in replies) < min(reply.received for reply in replies)


def describe_timing(replies):
    """Время каждого запроса от отправки первого и вывод: пересеклись или нет."""
    start = min(reply.sent for reply in replies)
    lines = [
        f"Request {number}: sent at +{(reply.sent - start) / MS:.2f} ms, "
        f"answered at +{(reply.received - start) / MS:.2f} ms"
        for number, reply in enumerate(replies, 1)
    ]
    verdict = "overlapped" if overlapped(replies) else "did not overlap, the round is not counted"
    return "\n".join([*lines, f"Requests {verdict}"])


def _fire(reply, session, settings, barrier, clock):
    """Работа потока: дождаться остальных и отправить. Исключение остаётся в reply."""
    reply.sent = clock()  # на случай, если барьер сломан и отправки не будет
    try:
        barrier.wait()
        reply.sent = clock()
        reply.response = session.send(reply.request, **settings)
    except Exception as error:
        reply.error = error
    reply.received = clock()


def _wall_clock():
    """Монотонные часы, привязанные ко времени суток: отчёту Allure нужно оно."""
    offset = time.time_ns() - time.perf_counter_ns()
    return lambda: time.perf_counter_ns() + offset


def _send_all(calls, barrier_timeout):
    sessions = [requests.Session() for _ in calls]
    try:
        replies, settings = [], []
        for call, session in zip(calls, sessions, strict=True):
            options = {"timeout": http_client.TIMEOUT, **call.kwargs}
            timeout = options.pop("timeout")
            request = session.prepare_request(requests.Request(call.method, call.url, **options))
            replies.append(Reply(call, request))
            # Как в Session.request: прокси и сертификаты из окружения.
            environment = session.merge_environment_settings(request.url, {}, None, None, None)
            settings.append({"timeout": timeout, **environment})
        for call, session in zip(calls, sessions, strict=True):
            session.get(urljoin(call.url, "/health"), timeout=http_client.TIMEOUT)
        barrier = threading.Barrier(len(calls), timeout=barrier_timeout)
        clock = _wall_clock()
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            futures = [
                pool.submit(_fire, reply, session, options, barrier, clock)
                for reply, session, options in zip(replies, sessions, settings, strict=True)
            ]
        for future in futures:
            future.result()
        return replies
    finally:
        for session in sessions:
            session.close()


def _raise_first_error(replies):
    """Исключение потока — в основном потоке; сломанный барьер — следствие, а не причина."""
    failed = [(n, reply) for n, reply in enumerate(replies, 1) if reply.error is not None]
    if not failed:
        return
    failed.sort(key=lambda item: isinstance(item[1].error, threading.BrokenBarrierError))
    error = failed[0][1].error
    for number, reply in failed:
        error.add_note(
            f"Concurrent request {number} ({reply.request.method} {reply.request.url}): "
            f"{type(reply.error).__name__}: {reply.error}"
        )
    raise error


def run_together(calls, title="Concurrent requests", barrier_timeout=BARRIER_TIMEOUT):
    """Отправляет запросы (http_client.Call) одновременно; список Reply — в порядке calls.

    Сначала в уборку попадают id всех успешных ответов, и только потом возможна
    ошибка: исключение потока или нарушение контракта.
    """
    assert len(calls) >= 2, "Concurrent requests: at least two calls are needed"
    replies = _send_all(calls, barrier_timeout)
    for reply in replies:
        if reply.response is not None:
            reply.call.register(reply.response)
    http_client.record_together(title, replies, describe_timing(replies))
    _raise_first_error(replies)
    for reply in replies:
        reply.call.check(reply.response)
    return replies


def required_rounds():
    """Число засчитанных раундов: CONCURRENCY_ROUNDS или ROUNDS; неверное — ValueError."""
    value = os.getenv(ROUNDS_VARIABLE)
    if value is None:
        return ROUNDS
    if not re.fullmatch(r"[1-9][0-9]*", value.strip()):
        raise ValueError(
            f"{ROUNDS_VARIABLE}={value!r}: expected a whole number of rounds, 1 or more "
            f"(unset the variable to use the default, {ROUNDS})"
        )
    return int(value)


@dataclass
class Round:
    """Засчитанный раунд; data — то, что вернул prepare() вместе с запросами."""

    number: int
    total: int
    attempt: int
    replies: list
    data: object


def counted_rounds(prepare, rounds=None):
    """Засчитанные раунды по одному; prepare() → (запросы, данные) — новые на каждую попытку.

    rounds=None — required_rounds().
    """
    rounds = required_rounds() if rounds is None else rounds
    max_attempts = rounds * ATTEMPTS_PER_ROUND
    counted = 0
    for attempt in range(1, max_attempts + 1):
        calls, data = prepare()
        replies = run_together(calls, f"Round {counted + 1} of {rounds}, attempt {attempt}")
        if not overlapped(replies):
            continue
        counted += 1
        yield Round(counted, rounds, attempt, replies, data)
        if counted == rounds:
            return
    raise ConcurrencyNotMeasured(
        f"Concurrency is not measured: requests overlapped in {counted} of {rounds} required "
        f"rounds after {max_attempts} attempts. This is a measurement error, not a server defect"
    )


def assert_one_winner(played, winner, loser, expected, found, details=""):
    """Ровно один успех (winner), остальные — отказ loser, на сервере — expected.

    winner и loser — как Reply.outcome; expected и found — состояние на сервере одной
    строкой, details — подробности для сообщения. Сообщение всегда называет и ответы,
    и состояние: по нему реестр дефектов узнаёт причину.
    """
    outcomes = [reply.outcome for reply in played.replies]
    wanted = Counter([winner] + [loser] * (len(outcomes) - 1))
    if Counter(outcomes) == wanted and found == expected:
        return
    requests_sent = [
        f"    {n}. {reply.request.method} {reply.request.url} -> {reply.outcome}"
        for n, reply in enumerate(played.replies, 1)
    ]
    timing = [f"    {line}" for line in describe_timing(played.replies).splitlines()]
    raise AssertionError(
        "\n".join(
            [
                f"Round {played.number} of {played.total} (attempt {played.attempt}): "
                f"concurrent requests broke the rule.",
                f"  Answers: expected one {winner} and one {loser}, got {' and '.join(outcomes)}",
                f"  On the server: expected {expected}, found {found}"
                + (f" ({details})" if details else ""),
                "  Requests:",
                *requests_sent,
                "  Timing:",
                *timing,
            ]
        )
    )
