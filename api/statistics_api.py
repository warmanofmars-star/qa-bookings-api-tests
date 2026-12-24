from api.http_client import send
from utils.contract import check_response


class StatisticsApi:
    def __init__(self, base_url, token=None, check_contract=True):
        """token=None — анонимный клиент: заголовок Authorization не отправляется.

        check_contract=True — каждый ответ проверяется по openapi.yaml (отложенно).
        """
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.check_contract = check_contract

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации.

        Нарушение не прерывает тест, а откладывается до его конца (check_response).
        """
        if self.check_contract:
            check_response(response, path, method)
        return response

    def get(self):
        """Статистика броней (BR-10): admin — scope all, user — scope own."""
        url = f"{self.base_url}/api/statistics"
        response = send("GET", url, headers=self.headers)
        return self._check(response, "/api/statistics", "get")
