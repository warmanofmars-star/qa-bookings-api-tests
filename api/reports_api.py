import time
from urllib.parse import urljoin

from api.http_client import polling, send
from utils.contract import check_response, describe_response

# Ожидание готовности отчёта (§7: «через несколько секунд»).
POLL_INTERVAL = 0.5  # с между запросами статуса
READY_TIMEOUT = 30  # с, дольше — отчёт считаем зависшим

# Тело не передаётся вовсе (POST без JSON): отличаем от явного None.
NO_BODY = object()


class ReportWaitError(AssertionError):
    """Отчёт не дождались: failed, таймаут или статус не прочитать."""


class ReportsApi:
    def __init__(self, base_url, token=None, check_contract=True):
        """token=None — анонимный клиент: заголовок Authorization не отправляется.

        check_contract=True — каждый ответ проверяется по openapi.yaml (отложенно).
        """
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.check_contract = check_contract

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации."""
        if self.check_contract:
            check_response(response, path, method)
        return response

    def url(self, path):
        """Полный URL по пути из ответа (Location, downloadUrl): относительный или полный."""
        return urljoin(f"{self.base_url}/", path)

    def create(self, body=NO_BODY):
        """Заказ отчёта; NO_BODY — запрос без тела (значения по умолчанию)."""
        url = f"{self.base_url}/api/reports"
        kwargs = {} if body is NO_BODY else {"json": body}
        response = send("POST", url, headers=self.headers, **kwargs)
        return self._check(response, "/api/reports", "post")

    def get(self, report_id):
        """Статус отчёта."""
        return self.get_url(f"{self.base_url}/api/reports/{report_id}")

    def get_url(self, url):
        """Статус по готовому адресу (например, из Location)."""
        response = send("GET", self.url(url), headers=self.headers)
        return self._check(response, "/api/reports/{id}", "get")

    def download(self, report_id):
        """Скачивание CSV."""
        return self.download_url(f"{self.base_url}/api/reports/{report_id}/download")

    def download_url(self, url):
        """Скачивание по готовому адресу (downloadUrl из статуса)."""
        response = send("GET", self.url(url), headers=self.headers)
        return self._check(response, "/api/reports/{id}/download", "get")

    def wait_ready(self, report_id, timeout=READY_TIMEOUT, interval=POLL_INTERVAL):
        """Опрос статуса до ready; тело последнего ответа."""
        with polling(f"Wait until report {report_id} is ready"):
            return wait_until_ready(self.get, report_id, timeout, interval)


def wait_until_ready(
    get_status,
    report_id,
    timeout=READY_TIMEOUT,
    interval=POLL_INTERVAL,
    clock=time.monotonic,
    sleep=time.sleep,
):
    """Опрашивает get_status(report_id) до status ready; возвращает тело ответа.

    Без фиксированного sleep: запрос сразу, затем каждые interval с, пока не
    истечёт timeout. ReportWaitError — status failed, неизвестный статус, ответ
    не 200 или таймаут; в сообщении id, последний статус и время ожидания.
    clock и sleep подменяются в selftests: без стенда и без реальных пауз.
    """
    started = clock()
    deadline = started + timeout
    while True:
        response = get_status(report_id)
        waited = clock() - started
        if response.status_code != 200:
            raise ReportWaitError(
                f"Cannot poll report {report_id} after {waited:.1f} s: "
                f"expected status 200.\n{describe_response(response)}"
            )
        try:
            body = response.json()
            status = body.get("status")
        except (ValueError, AttributeError):
            raise ReportWaitError(
                f"Cannot poll report {report_id}: body is not a JSON object.\n"
                f"{describe_response(response)}"
            ) from None
        if status == "ready":
            return body
        if status != "processing":
            raise ReportWaitError(
                f"Report {report_id} has status {status!r} after {waited:.1f} s "
                f"(expected ready).\n{describe_response(response)}"
            )
        remaining = deadline - clock()
        if remaining <= 0:
            raise ReportWaitError(
                f"Report {report_id} is not ready after {waited:.1f} s "
                f"(timeout {timeout} s, poll every {interval} s): last status {status!r}.\n"
                f"{describe_response(response)}"
            )
        # Последняя пауза — не дольше остатка: таймаут не превышается.
        sleep(min(interval, remaining))
