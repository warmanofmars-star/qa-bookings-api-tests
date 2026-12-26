"""Точка отправки запросов для всех клиентов api/.

Без отчёта Allure send() — это просто requests.request. С --alluredir плагин
tests/allure_report.py подключает записывающий объект (utils/allure_http.py),
и каждый запрос становится шагом отчёта. Сами клиенты об Allure не знают.

Запрос можно описать, не отправляя (Call): так одновременные запросы уходят из
потоков (utils/concurrency.py), а разбор ответа остаётся за клиентом.
"""

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

import requests

TIMEOUT = 10  # секунд на запрос

_recorder = None


def set_recorder(recorder):
    """Включает запись запросов в отчёт; None — выключает."""
    global _recorder
    _recorder = recorder


def send(method, url, **kwargs):
    """Отправляет запрос; kwargs — как у requests.request."""
    kwargs.setdefault("timeout", TIMEOUT)
    if _recorder is None:
        return requests.request(method, url, **kwargs)
    return _recorder.send(method, url, kwargs)


@dataclass(frozen=True)
class Call:
    """Запрос клиента, ещё не отправленный: что отправить и что сделать с ответом.

    register — запомнить созданный id для уборки, check — проверка контракта.
    """

    method: str
    url: str
    kwargs: dict
    check: Callable
    register: Callable = lambda response: None

    def send(self):
        """Обычная отправка: id — в уборку, потом проверка контракта."""
        response = send(self.method, self.url, **self.kwargs)
        self.register(response)
        self.check(response)
        return response


def record_together(title, replies, timing):
    """Одновременные запросы — один шаг отчёта; без Allure ничего не делает."""
    if _recorder is not None:
        _recorder.record_together(title, replies, timing)


def polling(title):
    """Контекст опроса: все запросы внутри — один шаг отчёта, а не десяток одинаковых."""
    return nullcontext() if _recorder is None else _recorder.polling(title)
