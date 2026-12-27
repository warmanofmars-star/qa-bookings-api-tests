# QA Bookings API Tests

English | [Русский](README.ru.md)

[![lint](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/lint.yml/badge.svg?branch=main)](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/lint.yml)
[![api-tests](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/api-tests.yml/badge.svg?branch=main)](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/api-tests.yml)

**[Live Allure report](https://warmanofmars-star.github.io/qa-bookings-api-tests/)**: results of the latest published run on `main`, both builds.

Automated API tests for QA Bookings, a hotel booking system with 50 rooms.
QA Bookings is a training application, not a real product. I started this project on a QA automation course and then continued it on my own.
The tests are black-box: expected results come from the requirements and the OpenAPI contract, not from the server code. The requirements document, `REQUIREMENTS.md`, is course material, so it is deliberately not in this repository.

## What is tested

| Area | Examples of checks |
|---|---|
| Bookings | field rules, 1–30 nights, room capacity, overlapping dates, price calculated by the server, status transitions |
| Access rights | anonymous, owner, another user and admin for each booking operation; another user's booking returns `404` |
| Auth | registration, login, duplicate e-mail, forged and unsigned tokens |
| Rooms | room list, filters, availability for given dates |
| Search | filters, sorting, pagination, invalid parameters |
| Statistics | counters and revenue before and after create, status change and delete |
| Reports | asynchronous CSV report: order, wait, download, check rows and columns |
| Service | health, readiness, build info, published API specification |
| Database | a created booking is saved in MongoDB, a changed one keeps correct values and types, a deleted one is removed |
| Concurrent requests | two requests at once for one slot, one status change or one e-mail: only one succeeds |

The full map of rules and tests is in [docs/COVERAGE.md](docs/COVERAGE.md).

## What makes this project interesting

- **Contract check in the API clients.** Responses are compared with the [OpenAPI contract](contracts/openapi.yaml). A test reports the broken business rule first and the contract violations after it: [utils/contract.py](utils/contract.py), [tests/contract_check.py](tests/contract_check.py).
- **Registry of known defects.** A test becomes `xfail` only if it fails for the recorded reason. If it fails differently or starts to pass, the run is red. The only exception is a defect that depends on timing (#34, #35, #36): if its test passes, the run stays green and the summary says "not reproduced": [tests/known_defects.yaml](tests/known_defects.yaml), [tests/known_defects.py](tests/known_defects.py).
- **Two builds, one test suite.** The same tests run on the stable build 3.0.0 and the release candidate 3.1.0-rc: [compose.tests.yaml](compose.tests.yaml).
- **Pairwise testing for search.** 36 rows cover every pair of values of 8 factors (user, filters, sort, page). A small model calculates the expected page: [data/search_pairwise.csv](data/search_pairwise.csv), [utils/search_model.py](utils/search_model.py).
- **Checks in MongoDB.** After `DELETE` a test looks for the document in the database. This check catches defect #6. After `PATCH` and `PUT` it compares values and types, and this catches #37: [tests/test_bookings_db.py](tests/test_bookings_db.py).
- **Concurrent requests.** Two requests start together from separate threads. A round counts only if the last request left before the first answer came, so a slow start is not taken for a correct server. These tests found #34, #35 and #36 on both builds: [tests/test_concurrency.py](tests/test_concurrency.py), [utils/concurrency.py](utils/concurrency.py).
- **Tests for the test code.** `selftests` check the contract check, the registry, the search model and more. They need no server: [selftests/](selftests/).
- **Secrets are masked in Allure results.** Tokens and passwords are replaced before the files are written. A separate script scans the results before CI publishes a report: [utils/masking.py](utils/masking.py), [scripts/scan_report_secrets.py](scripts/scan_report_secrets.py).

## Defects found

| Issue | What happens | Build | Broken rule |
|---|---|---|---|
| [#1](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/1) | `totalPrice` is a string in `GET /api/bookings/{id}` | 3.1.0-rc | BR-05 (server price), contract |
| [#2](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/2) | Validation errors of `POST /api/bookings` do not follow the `ErrorResponse` format | 3.1.0-rc | BR-11 (unified errors) |
| [#3](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/3) | A booking with `checkOut` equal to `checkIn` (0 nights) is accepted | 3.1.0-rc | BR-02 (valid period) |
| [#6](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/6) | `DELETE` keeps the document in MongoDB (soft delete) | 3.1.0-rc | BR-09 (physical delete) |
| [#10](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/10) | A partial overlap is accepted on create, `PATCH` and `PUT` | 3.1.0-rc | BR-04 (no overlap) |
| [#12](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/12) | A user can read another user's booking by id | 3.1.0-rc | BR-08 (data access) |
| [#13](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/13) | Items of `GET /api/bookings` have no `createdAt` | 3.1.0-rc | contract |
| [#20](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/20) | `GET /api/statistics` counts deleted bookings | 3.1.0-rc | BR-09 (physical delete), BR-10 (statistics) |
| [#26](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/26) | Login with a malformed e-mail returns `401` instead of `400` | 3.0.0, 3.1.0-rc | §8 (authorization), BR-11, contract |
| [#34](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/34) | Two concurrent `POST`, `PATCH` or `PUT` requests book the same room for the same dates | 3.0.0, 3.1.0-rc | BR-04 (no overlap) |
| [#35](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/35) | Two concurrent registrations with one e-mail create two users | 3.0.0, 3.1.0-rc | §8 (authorization), contract |
| [#36](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/36) | Two concurrent requests to confirm one booking both return `200` | 3.0.0, 3.1.0-rc | BR-06 (status transitions) |
| [#37](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/37) | `PATCH` saves `roomNumber` and `guests` in MongoDB as strings, so the overlap check and the room filter miss a moved booking | 3.1.0-rc | BR-04 (no overlap), §6 (search) |

## Current results

The newest numbers are in the [live Allure report](https://warmanofmars-star.github.io/qa-bookings-api-tests/). The table shows the results on 26 December 2026, from [docs/COVERAGE.md](docs/COVERAGE.md):

| Build | Tests | Passed | xfailed | Failed |
|---|---|---|---|---|
| 3.0.0 | 521 | 515 | 6 | 0 |
| 3.1.0-rc | 521 | 442 | 79 | 0 |

Here `xfailed` means "a known defect is still there". It does not mean a flaky test. The number of `xfailed` can be slightly lower if a race condition (#34, #35, #36) does not show up in a run: such a test counts as passed. One defect can affect many tests: #2 alone explains 47 of the 79.

## Tech stack

Python 3.14, pytest, requests, jsonschema, PyMongo, Allure, Docker Compose, GitHub Actions, Jenkins, ruff, pre-commit, pip-tools, Dependabot.

## CI

```mermaid
flowchart LR
    A[pre-push hook] --> B[GitHub Actions]
    B --> C[merge to main]
    C --> D[GitHub Actions on main]
    D --> E[Allure report on GitHub Pages]
    C --> F[local Jenkins]
    F --> G[Allure report in Jenkins]
    D --> H[Telegram]
    F --> H
```

The pre-push hook runs all API tests on the local 3.0.0 build. GitHub Actions runs linters, selftests and the API tests on both builds for each pull request. After a merge, the tests run again on `main`, and GitHub Actions publishes the Allure report on GitHub Pages, also when tests fail. A webhook starts the same tests in a local Jenkins, which keeps its own Allure report on that machine. Each GitHub Actions run, pull requests included, also saves the report as an artifact. Both CI systems send the results to Telegram; for a pull request, a message comes only when something fails.

## Project structure

| Folder | Contents |
|---|---|
| `.github/` | GitHub Actions workflows and Dependabot settings |
| `api/` | API clients |
| `ci/` | scripts shared by Jenkins and GitHub Actions |
| `contracts/` | OpenAPI contract |
| `data/` | test data, room table, pairwise table |
| `db/` | access to MongoDB |
| `docs/` | documentation |
| `scripts/` | pre-push hook, secret scanner and translation check |
| `selftests/` | tests for the test code |
| `tests/` | API tests, pytest plugins, registry of known defects |
| `utils/` | contract check, masking, models and helpers |

## Running the tests

**The Docker images of the application are private, because they are course material. Without access to them you can run only the selftests.**

Selftests from scratch (Python 3.14):

```sh
git clone https://github.com/warmanofmars-star/qa-bookings-api-tests.git
cd qa-bookings-api-tests
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest selftests
```

With the application running on `http://localhost:8080`:

```sh
python -m pytest            # all API tests
python -m pytest -m smoke   # quick check
```

Docker, the second build and Allure are described in [docs/development.md](docs/development.md) (in Russian).

## Known limitations

- An expired token is not tested. It needs the signing secret or a stand with a short token lifetime.
- `/ready` with the database down is not tested.
- `POST /api/testing/reset` is not tested, because it deletes all data.
- Some rules in the specification are unclear. They are listed as [open questions](docs/COVERAGE.md#5-open-questions-to-the-specification).

## How the project is developed

Changes are made in branches and merged through pull requests. A new defect gets a GitHub issue first, and only then an entry in the registry.
The code was written with the help of an AI agent (Claude Code). Planning, review and merging are done by me.
The API contract, `contracts/openapi.yaml`, was written by the course instructor and is used with her permission.

## Documentation

- [Coverage map, open questions and defects](docs/COVERAGE.md)
- [Development guide](docs/development.md) (in Russian)
- [Jenkins setup](docs/jenkins-setup.md) (in Russian)
- [GitHub Actions: images, reports and notifications](docs/github-actions.md) (in Russian)

## License

The code in this repository is licensed under the [Apache License 2.0](LICENSE).

- `contracts/openapi.yaml` was written by the course instructor and is not covered by this license.
- The Docker images of the application are not published.

<!-- translations: README.md=d7faa28296c2 README.ru.md=3086e8f2e439 -->
