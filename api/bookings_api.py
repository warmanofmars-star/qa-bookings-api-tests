import requests

from utils.contract import assert_matches_openapi


class CreatedIds:
    """Реестр id созданных броней для уборки. Дубли не добавляются:
    повторный DELETE дал бы 404 и ложный провал уборки."""

    def __init__(self):
        self._ids = []

    def add(self, booking_id):
        if booking_id not in self._ids:
            self._ids.append(booking_id)

    def __iter__(self):
        return iter(list(self._ids))

    def __len__(self):
        return len(self._ids)


class BookingsApi:
    def __init__(self, base_url, token=None, check_contract=True, created_ids=None):
        """token=None — анонимный клиент: заголовок Authorization не отправляется.

        check_contract=True — каждый ответ проверяется по openapi.yaml.
        created_ids — реестр CreatedIds: id каждой созданной брони (201)
        попадает туда ДО проверки контракта, чтобы уборка сработала
        даже при дефекте в теле ответа.
        """
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.check_contract = check_contract
        self.created_ids = created_ids

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации."""
        if self.check_contract:
            assert_matches_openapi(response, path, method)
        return response

    def _register_created(self, response):
        """Запоминает id созданной брони. Не падает, если тело не JSON или без id:
        понятную ошибку потом даст проверка контракта."""
        if self.created_ids is None or response.status_code != 201:
            return
        try:
            booking_id = response.json().get("id")
        except (ValueError, AttributeError):
            return
        if booking_id:
            self.created_ids.add(booking_id)

    def create(self, payload):
        url = f"{self.base_url}/api/bookings"
        response = requests.post(url, json=payload, headers=self.headers, timeout=10)
        self._register_created(response)
        return self._check(response, "/api/bookings", "post")

    def delete(self, booking_id):
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = requests.delete(url, headers=self.headers, timeout=10)
        return self._check(response, "/api/bookings/{id}", "delete")

    def get(self, booking_id):
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = requests.get(url, headers=self.headers, timeout=10)
        return self._check(response, "/api/bookings/{id}", "get")
