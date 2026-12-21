import requests

from utils.contract import check_response


class RoomsApi:
    def __init__(self, base_url, check_contract=True):
        """Публичные эндпоинты номеров: токен не нужен.

        check_contract=True — каждый ответ проверяется по openapi.yaml (отложенно).
        """
        self.base_url = base_url
        self.check_contract = check_contract

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации.

        Нарушение не прерывает тест, а откладывается до его конца (check_response).
        """
        if self.check_contract:
            check_response(response, path, method)
        return response

    def availability(self, **params):
        """Свободные номера на период; params — query-параметры
        (checkIn, checkOut, guests, category)."""
        url = f"{self.base_url}/api/rooms/availability"
        response = requests.get(url, params=params, timeout=10)
        return self._check(response, "/api/rooms/availability", "get")
