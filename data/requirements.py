"""Правила REQUIREMENTS.md: номер в маркере br(...) → понятное название.

Единственное место с названиями. Неизвестный номер в маркере — ошибка сборки
тестов (tests/allure_report.py), а не безымянная группа в отчёте.
"""

RULES = {
    "BR-01": "Room exists",
    "BR-02": "Valid period",
    "BR-03": "Room capacity",
    "BR-04": "No overlapping bookings",
    "BR-05": "Price is calculated by the server",
    "BR-06": "Status transitions",
    "BR-07": "Cancelled booking is frozen",
    "BR-08": "Data access",
    "BR-09": "Physical delete by admin only",
    "BR-10": "Statistics",
    "BR-11": "Unified error format",
    "§2": "Roles",
    "§3": "Rooms",
    "§4": "Booking fields",
    "§6": "Search, sorting, pagination",
    "§7": "Reports",
    "§8": "Authorization",
    "§9": "Service endpoints",
}


def rule_title(rule):
    """«BR-04. No overlapping bookings»; неизвестный номер — ValueError."""
    if rule not in RULES:
        raise ValueError(f"unknown rule {rule!r}, known: {', '.join(RULES)} (data/requirements.py)")
    return f"{rule}. {RULES[rule]}"
