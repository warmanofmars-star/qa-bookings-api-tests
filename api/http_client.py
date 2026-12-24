"""Единственная точка отправки запросов для всех клиентов api/.

Без отчёта Allure send() — это просто requests.request. С --alluredir плагин
tests/allure_report.py подключает записывающий объект (utils/allure_http.py),
и каждый запрос становится шагом отчёта. Сами клиенты об Allure не знают.
"""

from contextlib import nullcontext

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


def polling(title):
    """Контекст опроса: все запросы внутри — один шаг отчёта, а не десяток одинаковых."""
    return nullcontext() if _recorder is None else _recorder.polling(title)
