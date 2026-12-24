from api.http_client import send
from utils.contract import check_response


class RoomsApi:
    def __init__(self, base_url, token=None, check_contract=True):
        """Публичные эндпоинты номеров: токен не нужен.

        token — только для проверки, что с токеном ответ тот же (матрица доступа);
        token=None — заголовок Authorization не отправляется.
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

    def _get(self, path, params=None):
        url = f"{self.base_url}{path}"
        return send("GET", url, params=params, headers=self.headers)

    def list(self, **params):
        """Все номера; params — фильтры (category, minCapacity, maxPrice)."""
        return self._check(self._get("/api/rooms", params), "/api/rooms", "get")

    def get(self, number):
        """Один номер; number подставляется в путь как есть (можно строку: "abc")."""
        response = self._get(f"/api/rooms/{number}")
        return self._check(response, "/api/rooms/{number}", "get")

    def availability(self, **params):
        """Свободные номера на период; params — query-параметры
        (checkIn, checkOut, guests, category)."""
        response = self._get("/api/rooms/availability", params)
        return self._check(response, "/api/rooms/availability", "get")
