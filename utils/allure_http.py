"""Запросы и ответы в отчёте Allure: шаг «POST /api/bookings → 201» с вложениями.

Подключается к api/http_client.py только при --alluredir. Секреты в тексте
вложений маскируются здесь до обрезки (обрезанный токен шаблон мог бы не узнать)
и ещё раз при записи файла (tests/allure_report.py).
"""

import json
import warnings
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests
from allure_commons.model2 import Status, StatusDetails, TestStepResult
from allure_commons.types import AttachmentType
from allure_commons.utils import now, uuid4

from utils.masking import mask, remember

BODY_LIMIT = 10_000  # символов тела во вложении


class AllureRecordWarning(UserWarning):
    """Запрос не удалось записать в отчёт; на исход теста это не влияет."""


@dataclass
class Exchange:
    """Один запрос: ответ или сетевая ошибка."""

    method: str
    url: str
    start: int
    stop: int
    request: requests.PreparedRequest | None = None
    response: requests.Response | None = None
    error: Exception | None = None

    @property
    def title(self):
        outcome = type(self.error).__name__ if self.error else self.response.status_code
        return f"{self.method.upper()} {urlsplit(self.url).path or '/'} → {outcome}"


def truncate(text, limit=BODY_LIMIT):
    """Обрезает длинный текст и пишет, сколько символов убрано."""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… [truncated: {len(text) - limit} of {len(text)} characters removed]"


def format_body(body, content_type=""):
    """Тело для вложения: JSON с отступами, остальное (CSV, HTML, YAML) как текст."""
    if not body:
        return "(empty body)"
    text = body.decode("utf-8", errors="replace") if isinstance(body, bytes) else str(body)
    if "json" in content_type.lower():
        try:
            text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except ValueError:
            pass  # тело не JSON, хотя заголовок обещал: показываем как есть
    return truncate(mask(text))


def _format(first_line, headers, body):
    lines = [first_line, "", *(f"{name}: {value}" for name, value in headers.items())]
    return mask("\n".join(lines)) + f"\n\n{body}"


def format_request(exchange):
    request = exchange.request
    if request is None:  # запрос не удалось даже собрать (например, неверный URL)
        return mask(f"{exchange.method.upper()} {exchange.url}")
    body = format_body(request.body, request.headers.get("Content-Type", ""))
    return _format(f"{request.method} {request.url}", request.headers, body)


def format_response(exchange):
    response = exchange.response
    status = f"{response.status_code} {response.reason or ''}".rstrip()
    lines = [f"{status}, {response.elapsed.total_seconds() * 1000:.0f} ms"]
    lines += [f"Redirect: {step.status_code} {step.url}" for step in response.history]
    if response.history:
        lines.append(f"Final URL: {response.url}")
    body = format_body(response.content, response.headers.get("Content-Type", ""))
    return _format("\n".join(lines), response.headers, body)


class _Poll:
    """Опрос: сколько запросов сделано и последний из них."""

    def __init__(self):
        self.count = 0
        self.last = None


class HttpRecorder:
    """Отправляет запросы и пишет их шагами; reporter — AllureReporter из allure-pytest."""

    def __init__(self, reporter):
        self.reporter = reporter
        self._poll = None

    def send(self, method, url, kwargs):
        self._remember_secrets(kwargs)
        start = now()
        try:
            response = requests.request(method, url, **kwargs)
        except requests.RequestException as error:
            self._record(Exchange(method, url, start, now(), request=error.request, error=error))
            raise
        # После редиректа response.request — уже второй запрос; показываем исходный.
        first = response.history[0] if response.history else response
        self._record(Exchange(method, url, start, now(), request=first.request, response=response))
        return response

    @contextmanager
    def polling(self, title):
        """Один шаг на весь опрос; внутри него — только последний запрос."""
        poll, uuid, start = _Poll(), uuid4(), now()
        step = TestStepResult(name=title, start=start)
        self.reporter.start_step(None, uuid, step)
        self._poll = poll
        status, details = Status.PASSED, None
        try:
            yield
        except Exception as error:
            status = Status.FAILED if isinstance(error, AssertionError) else Status.BROKEN
            details = StatusDetails(message=f"{type(error).__name__}: {error}")
            raise
        finally:
            self._poll = None
            if poll.last is not None:
                self._record(poll.last)
            stop = now()
            step.name = f"{title}: {poll.count} request(s), {(stop - start) / 1000:.1f} s"
            self.reporter.stop_step(uuid, stop=stop, status=status, statusDetails=details)

    def record_together(self, title, replies, timing):
        """Одновременные запросы (utils/concurrency.py) — один шаг: запрос и ответ каждого
        и время. Вызывается из основного потока, когда все ответы уже получены."""
        try:
            for reply in replies:
                self._remember_secrets(reply.call.kwargs)
            self._write_together(title, replies, timing)
        except Exception as error:  # отчёт не должен менять исход теста
            warnings.warn(
                AllureRecordWarning(f"Requests are not recorded: {type(error).__name__}"),
                stacklevel=2,
            )

    def _write_together(self, title, replies, timing):
        uuid = uuid4()
        name = f"{title} → {', '.join(reply.outcome for reply in replies)}"
        start = min(reply.sent for reply in replies) // 1_000_000
        stop = max(reply.received for reply in replies) // 1_000_000
        self.reporter.start_step(None, uuid, TestStepResult(name=name, start=start))
        status, details = Status.PASSED, None
        try:
            if self.reporter.get_item(uuid) is None:
                return  # запросы вне теста и фикстуры: прикрепить не к чему
            for number, reply in enumerate(replies, 1):
                exchange = Exchange(
                    reply.request.method,
                    reply.request.url,
                    reply.sent,
                    reply.received,
                    request=reply.request,
                    response=reply.response,
                    error=reply.error,
                )
                self._attach(uuid, f"Request {number}", format_request(exchange))
                if reply.error is None:
                    self._attach(uuid, f"Response {number}", format_response(exchange))
                else:
                    status = Status.BROKEN
                    message = f"{type(reply.error).__name__}: {reply.error}"
                    details = details or StatusDetails(message=message)
                    self._attach(uuid, f"Error {number}", mask(message))
            self._attach(uuid, "Timing", timing)
        finally:
            self.reporter.stop_step(uuid, stop=stop, status=status, statusDetails=details)

    @staticmethod
    def _remember_secrets(kwargs):
        """Пароль и пара Basic из запроса маскируются дальше в любом тексте отчёта."""
        body = kwargs.get("json")
        if isinstance(body, dict):
            remember(body.get("password"))
        scheme, _, credentials = (
            (kwargs.get("headers") or {}).get("Authorization", "").partition(" ")
        )
        if scheme.lower() == "basic":
            remember(credentials, "Authorization")

    def _record(self, exchange):
        if self._poll is not None:
            self._poll.count += 1
            self._poll.last = exchange
            return
        try:
            self._write_step(exchange)
        except Exception as error:  # отчёт не должен менять исход теста
            warnings.warn(
                AllureRecordWarning(f"Request is not recorded: {type(error).__name__}"),
                stacklevel=2,
            )

    def _write_step(self, exchange):
        uuid = uuid4()
        self.reporter.start_step(
            None, uuid, TestStepResult(name=exchange.title, start=exchange.start)
        )
        status, details = Status.PASSED, None
        try:
            if self.reporter.get_item(uuid) is None:
                return  # запрос вне теста и фикстуры: прикрепить не к чему
            self._attach(uuid, "Request", format_request(exchange))
            if exchange.error is None:
                self._attach(uuid, "Response", format_response(exchange))
            else:
                status = Status.BROKEN
                message = f"{type(exchange.error).__name__}: {exchange.error}"
                details = StatusDetails(message=message)
                self._attach(uuid, "Network error", mask(message))
        finally:
            self.reporter.stop_step(uuid, stop=exchange.stop, status=status, statusDetails=details)

    def _attach(self, parent_uuid, name, text):
        self.reporter.attach_data(
            uuid4(),
            text,
            name=name,
            attachment_type=AttachmentType.TEXT,
            parent_uuid=parent_uuid,
        )
