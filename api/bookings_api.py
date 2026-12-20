import requests


class BookingsApi:
    def __init__(self, base_url, token=None):
        """token=None — анонимный клиент: заголовок Authorization не отправляется."""
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    def create(self, payload):
        url = f"{self.base_url}/api/bookings"
        return requests.post(url, json=payload, headers=self.headers, timeout=10)

    def delete(self,booking_id):
        url = f"{self.base_url}/api/bookings/{booking_id}"
        return requests.delete(url, headers=self.headers, timeout=10)

    def get(self, booking_id):
        url = f"{self.base_url}/api/bookings/{booking_id}"
        return requests.get(url, headers=self.headers, timeout=10)

