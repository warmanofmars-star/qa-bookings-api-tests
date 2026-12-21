# Test coverage map — QA Bookings API

Living map of what the automated suite checks against the requirements and what is still missing.
Sources of truth: `REQUIREMENTS.md` (BR-01 … BR-11) and `contracts/openapi.yaml` (17 operations).
The tests are black-box: expected behaviour comes from these two documents only, never from the server code.

**Baseline (21.12.2026):** 33 tests. 3.0.0 stable → 33 passed. 3.1.0-rc → 25 passed / 8 failed = 4 regressions (#1, #2, #3, #6). All BR-06 / BR-07 tests pass on 3.1.0-rc.

**Legend:** ✅ covered · ⚠️ partially covered · ❌ not covered · **P1/P2/P3**: priority (risk × importance)

---

## 1. Roles used in tests

| Role | Account | Why it is needed |
|---|---|---|
| Anonymous | no token | public endpoints; `401` on every protected endpoint |
| User (owner) | anna | own bookings, own statistics and reports |
| User (other) | mark | someone else's booking → `404` (BR-08) |
| Admin | admin | all bookings, physical delete, `scope: all` statistics |

---

## 2. Business rules

| Rule | Status | Covered now | Missing (test ideas) | Prio |
|---|---|---|---|---|
| **BR-01** room exists | ⚠️ | `roomNumber` 0, 51 → 400 | valid bounds 1 and 50 → 201; `"12"` as a string → 400 (stated in REQUIREMENTS); `12.5`; `null` | P2 |
| **BR-02** valid period | ⚠️ | 0 / 1 / 30 / 31 nights (0 nights catches **#3**) | `checkOut` before `checkIn`; impossible date `2030-02-30`; wrong format; `checkIn` yesterday → 400; `checkIn` today → 201. "Today" must come from `GET /api/info` (server date, UTC), not from the local clock | P1 |
| **BR-03** capacity | ⚠️ | 3 guests in standard → 400 | `guests: 0`; upper bound per category: standard 2 ✅ / 3 ❌, deluxe 3 ✅ / 4 ❌, suite 4 ✅ / 5 ❌ | P2 |
| **BR-04** no overlap | ❌ | — | same period → 409; partial overlap left and right; inner and outer period; touching `[checkIn, checkOut)` → 201 (both sides); overlap with a **cancelled** booking → 201; same dates in another room → 201; PUT/PATCH moving into an overlap → 409; PUT of a booking onto its own dates → 200 (excludes itself); availability endpoint hides the booked room | **P1** |
| **BR-05** server price | ⚠️ | standard 2 nights = 160 | deluxe and suite prices; client-sent `totalPrice` / `nights` / `status` ignored; price recalculated after PATCH of dates or room; `totalPrice` type in every response (**#1**) | P1 |
| **BR-06** status transitions | ✅ | `test_booking_status.py`: allowed pending→confirmed (admin), pending→cancelled and confirmed→cancelled (owner) → 200, new status in the response and in a later GET; all 6 forbidden transitions, same status included (admin) → 409 `INVALID_STATUS_TRANSITION`, status unchanged; `"archived"` and empty body → 400 `VALIDATION_ERROR` with `status` in `details` | user confirms own booking: blocked by open question 2; status change of someone else's booking → 404 is part of BR-08 | **P1** |
| **BR-07** cancelled is frozen | ✅ | `test_booking_cancelled.py`: PUT (full body, same slot, new `notes`) and PATCH `notes` on a cancelled booking → 409 `BOOKING_CANCELLED`, GET shows the booking unchanged; control: PATCH `notes` on pending and confirmed → 200 | PATCH of other fields (dates, room, guests) on a cancelled booking | **P1** |
| **BR-08** data access | ❌ | — | other user: GET / PUT / PATCH / status → 404; list returns only own bookings; admin sees and changes everyone's | **P1** |
| **BR-09** physical delete | ⚠️ | user → 403; admin → 204 (only inside cleanup) | after delete: GET → 404, absent in MongoDB, not counted in statistics or reports. On 3.1.0-rc a soft delete was found manually (**#6**): the document stays in MongoDB with `deleted: true` | P2 |
| **BR-10** statistics | ❌ | — | `scope` own / all; `total`, `byStatus`, `byCategory` change as expected; `totalRevenue` counts **confirmed only** | P2 |
| **BR-11** unified errors | ⚠️ | `VALIDATION_ERROR` on login and booking create; `test_booking_length_boundaries` (400 via `assert_error`); one contract check (catches **#2**); automatic contract check of every response inside the API clients | `ErrorResponse` for 401, 403, 404, 409 on every endpoint;  | **P1** |

## 3. Other requirements

| Area | Status | Covered now | Missing (test ideas) | Prio |
|---|---|---|---|---|
| §4 Field rules | ❌ | — | `name` 2–100 chars; invalid `email`; `notes` ≤ 500 chars; omitted `notes` → `""` | P3 |
| §6 Search, sort, pagination | ❌ | — | each filter; filters combined with AND; every `sort` field and `-` prefix; default `-createdAt`; `page` / `limit` bounds (limit 1–100); `total` / `totalPages`. Use **pairwise** for combinations | P3 |
| §7 Reports (async) | ❌ | — | POST → 202 `processing`; polling until `ready`; download before ready → 409 `REPORT_NOT_READY`; CSV header and rows; content follows BR-08; `filters.status` | P3 |
| §8 Auth | ⚠️ | admin / user login; wrong password → 401; missing password → 400 | no token, malformed or tampered token → 401; `GET /api/auth/me`; register → 201, password never returned; duplicate email → 409; register field rules (password 8–64) | P2 |
| Rooms | ❌ | — | list and filters (`category`, `minCapacity`, `maxPrice`); `/rooms/12` → 200; `/rooms/0` → 400; `/rooms/51` → 404; availability excludes overlapping rooms | P3 |
| §9 Service | ❌ | — | smoke: `/health` 200, `/ready` 200 + `database: up`, `/api/info` fields | P3 |
| DB layer | ⚠️ | created booking saved | update persisted; delete removes the document | P2 |

---

## 4. Access matrix (expected status codes)

Booking `{id}` belongs to anna. One parametrized test can drive this whole table.

| Operation | Anonymous | anna (owner) | mark (other) | admin |
|---|---|---|---|---|
| `GET /health`, `/ready`, `/api/info` | 200 | 200 | 200 | 200 |
| `POST /api/auth/register`, `/login` | public | public | public | public |
| `GET /api/auth/me` | 401 | 200 | 200 | 200 |
| `GET /api/rooms`, `/rooms/availability`, `/rooms/{n}` | 200 | 200 | 200 | 200 |
| `GET /api/bookings` | 401 | 200 (own) | 200 (own) | 200 (all) |
| `POST /api/bookings` | 401 | 201 | 201 | 201 |
| `GET /api/bookings/{id}` | 401 | 200 | **404** | 200 |
| `PUT /api/bookings/{id}` | 401 | 200 | **404** | 200 |
| `PATCH /api/bookings/{id}` | 401 | 200 | **404** | 200 |
| `PATCH /api/bookings/{id}/status` | 401 | 200 ¹ | **404** | 200 |
| `DELETE /api/bookings/{id}` | 401 | 403 | 403 ² | 204 |
| `GET /api/statistics` | 401 | 200 `own` | 200 `own` | 200 `all` |
| `POST /api/reports` | 401 | 202 | 202 | 202 |
| `GET /api/reports/{id}`, `/download` | 401 | 200 | 404 ³ | 200 ³ |
| `POST /api/testing/reset` | excluded from the regular suite: it deletes **all** data | | | |

¹ ² ³ — see open questions below.

---

## 5. Open questions to the specification

1. **DELETE of someone else's booking by a user:** `403` (BR-09: "user receives 403") or `404` (BR-08: do not reveal existence)? The documents conflict; the matrix assumes 403.
2. **Can a user confirm their own booking** (`pending → confirmed`)? BR-06 does not restrict transitions by role; in a real hotel confirmation is usually an admin action.
3. **Reports of another user / admin:** not stated explicitly. Assumed by analogy with BR-08: other user → 404, admin → 200.

## 6. Test design principles

- Contract check on the operation under test; read-back GETs used only to verify a business rule skip it — the GET contract is owned by dedicated tests. One defect should fail as few tests as possible (defect localization).
- Data isolation: every created booking is removed automatically through the cleanup registry, and every test gets its own non-overlapping slot (room + dates).

## 7. Known defects found by the suite

| Issue | Build | Rule | Caught by |
|---|---|---|---|
| [#1](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/1) `totalPrice` is a string in `GET /api/bookings/{id}` | 3.1.0-rc | BR-05, contract | `test_booking_by_id_matches_schema`, `test_get_booking_by_id` |
| [#2](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/2) booking validation errors ignore `ErrorResponse` | 3.1.0-rc | BR-11 | `test_validation_error_contract`, `test_invalid_field_is_rejected` ×3, `test_booking_length_boundaries[31-400]` |
| [#3](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/3) `checkOut == checkIn` accepted | 3.1.0-rc | BR-02 | `test_booking_length_boundaries[0-400]` |
| [#6](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/6) DELETE keeps the document in MongoDB (soft delete) | 3.1.0-rc | BR-09 | found manually, no automated test yet |

## 8. Enablers (needed before the suite grows)

| Enabler | Why | Status       |
|---|---|--------------|
| Collision-free test data | random room + random dates may overlap (BR-04 → 409) once there are hundreds of tests or a parallel run | Done (PR #5) |
| Error assertion helper | `KeyError: 'error'` hides the real body; one helper should check status, `ErrorResponse` and `code` and print the body on failure | Done (PR #5) |
| Contract check in the API client | every response is validated against `openapi.yaml` automatically | Done (PR #7) |
| Fixtures for mark and an anonymous client | needed by BR-08 and the access matrix | Done (PR #5) |
| `@pytest.mark.br("BR-xx")` markers | traceability: run or report by rule | Done (PR #5) |
| One source for the Booking schema | `schemas/booking.json` duplicated the OpenAPI schema; removed, tests use `components.schemas.Booking` | Done (PR #7) |
