"""Сравнение спецификаций (utils/spec_diff.py) и отбор номеров по §3 (data/rooms.py): без стенда."""

import copy

import pytest

from data.rooms import ALL_ROOMS, rooms_matching
from utils.spec_diff import format_differences, spec_differences

SPEC = {
    "paths": {"/api/rooms/{number}": {"get": {"parameters": [{"name": "number"}]}}},
    "components": {"schemas": {"Room": {"required": ["number", "capacity"], "minimum": 1}}},
}


def test_equal_specs_have_no_differences():
    assert spec_differences(SPEC, {**SPEC}) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda spec: spec["components"]["schemas"]["Room"].update(minimum=0),
            ["changed /components/schemas/Room/minimum: 1 -> 0"],
        ),
        (
            lambda spec: spec["components"]["schemas"]["Room"].pop("minimum"),
            ["missing /components/schemas/Room/minimum: 1"],
        ),
        (
            lambda spec: spec["components"]["schemas"]["Room"].update(maximum=50),
            ["unexpected /components/schemas/Room/maximum: 50"],
        ),
        (
            lambda spec: spec["components"]["schemas"]["Room"]["required"].append("floor"),
            [
                'changed /components/schemas/Room/required: ["number", "capacity"] -> '
                '["number", "capacity", "floor"]'
            ],
        ),
        (
            # «/» в ключе пути экранируется как в JSON Pointer.
            lambda spec: spec["paths"]["/api/rooms/{number}"]["get"]["parameters"][0].update(
                name="id"
            ),
            ['changed /paths/~1api~1rooms~1{number}/get/parameters/0/name: "number" -> "id"'],
        ),
        (
            # True == 1 в Python, но это разные значения JSON.
            lambda spec: spec["components"]["schemas"]["Room"].update(minimum=True),
            ["changed /components/schemas/Room/minimum: 1 -> true"],
        ),
    ],
    ids=["changed", "missing", "unexpected", "list-length", "escaped-key", "bool-vs-int"],
)
def test_one_change_is_one_line(change, expected):
    actual = copy.deepcopy(SPEC)
    change(actual)
    assert spec_differences(SPEC, actual) == expected


def test_format_lists_differences_and_cuts_the_rest():
    lines = [f"changed /x/{n}: 1 -> 2" for n in range(5)]
    text = format_differences("a vs b", lines, limit=2)
    assert text.splitlines() == [
        "a vs b: 5 difference(s)",
        "  - changed /x/0: 1 -> 2",
        "  - changed /x/1: 1 -> 2",
        "  … and 3 more",
    ]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({}, list(range(1, 51))),
        ({"category": "deluxe"}, list(range(31, 46))),
        ({"min_capacity": 3}, list(range(31, 51))),
        ({"max_price": 139.99}, list(range(1, 31))),
        ({"max_price": 140}, list(range(1, 46))),
        ({"category": "suite", "max_price": 200}, []),
        ({"category": "deluxe", "min_capacity": 3, "max_price": 140}, list(range(31, 46))),
    ],
)
def test_rooms_matching_follows_table(filters, expected):
    assert ALL_ROOMS == list(range(1, 51))
    assert rooms_matching(**filters) == expected
