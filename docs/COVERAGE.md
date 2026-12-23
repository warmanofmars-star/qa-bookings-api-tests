# Test coverage map — QA Bookings API

Living map of what the automated suite checks against the requirements and what is still missing.
Sources of truth: `REQUIREMENTS.md` (BR-01 … BR-11) and `contracts/openapi.yaml` (17 operations).
The tests are black-box: expected behaviour comes from these two documents only, never from the server code.

**Baseline (23.12.2026):** 216 tests (105 + 21 BR-05 in `test_booking_price.py` + 13 BR-10 / BR-09 in `test_statistics.py` + 1 BR-09 in `test_bookings_db.py` + 52 field rules of POST in `test_booking_fields.py` + 24 field rules of PUT / PATCH in `test_booking_update_fields.py`); the contract check reports every schema violation of a response and validates `format: date-time`. 3.0.0 stable → 216 passed (the known-defects registry has no entries for this build). 3.1.0-rc → 147 passed / 69 xfailed / 0 failed with the registry, 147 passed / 69 failed with `--no-known-defects`: #1 — 4 (`test_booking_by_id_matches_schema`, `test_get_booking_by_id`, `GET-booking/owner`, `GET-booking/admin`; the last two fail on the contract only); #2 — 47 (5 old + 42 of `test_booking_fields.py`: every rejected POST; each 400 body gives two schema errors: `'error' is a required property` and `'message' was unexpected`; PUT / PATCH 400 bodies on 3.1.0-rc are valid `ErrorResponse`, all 24 tests of `test_booking_update_fields.py` pass); #3 — 1 (the created 0-night booking also violates `Booking.nights` minimum 1); #10 — 6 (no contract violations); #12 BR-08 read leak — 2 (mark reads anna's booking → `200`; #1 in their "Contract violations" section is a consequence of the leak, not a separate cause); #13 contract defect — 5 (`GET /api/bookings` items have no `createdAt`, reported once per response as `items/*` with the number of items; the ownership checks of these tests pass, so there is no leak through the list or the `name` filter). No contract violation on 3.1.0-rc is left unexplained by the registry. #6 — 1 (`test_deleted_booking_is_removed_from_db`: the document stays in MongoDB with `deleted: True`); #20 — 3 (`test_deleted_booking_is_not_counted`, `test_statistics_total_matches_booking_list_after_delete` [user, admin]: the deleted booking is still counted; the tests create and delete their own booking, so they fail the same way alone and on a clean stand). All BR-05, BR-06, BR-07 tests pass on 3.1.0-rc; apart from the error format (#2) 3.1.0-rc validates fields the same way as 3.0.0: no new defect. The mechanism itself (contract check, deferred check, registry) is covered by `selftests/` — 32 tests, no stand needed.

**Legend:** ✅ covered · ⚠️ partially covered · ❌ not covered · **P1/P2/P3**: priority (risk × importance)

---

## 1. Roles used in tests

| Role | Account | Why it is needed |
|---|---|---|
| Anonymous | no token | public endpoints; `401` on every protected endpoint |
| Invalid token | malformed Bearer token | `401` on every protected endpoint (§8 Auth) |
| User (owner) | anna | own bookings, own statistics and reports |
| User (other) | mark | someone else's booking → `404` (BR-08) |
| Admin | admin | all bookings, physical delete, `scope: all` statistics |

---

## 2. Business rules

| Rule | Status | Covered now | Missing (test ideas) | Prio |
|---|---|---|---|---|
| **BR-01** room exists | ✅ | `roomNumber` 0, 51 → 400 (`test_booking_validation.py`); 1 and 50 → 201 (`test_booking_price.py`); `"12"` (string), `12.5`, `null` → 400 with `roomNumber` in `details` (`test_booking_fields.py`); PUT and PATCH with 51 → 400, booking unchanged (`test_booking_update_fields.py`) | — | P2 |
| **BR-02** valid period | ✅ | 0 / 1 / 30 / 31 nights (0 nights catches **#3**). `test_booking_fields.py`: `checkOut` before `checkIn` → 400 `checkOut`; impossible date (30 February; 29 February of a common year) in `checkIn` and in `checkOut` → 400 with that field; wrong format → 400 with that field: `checkIn` — `dd.mm.yyyy`, `yyyy/mm/dd`, no leading zeros, with time, `""`, a number, `null`; `checkOut` — no leading zeros, with time, `null`; 29 February of the nearest leap year (computed from the server date) as `checkIn` and as `checkOut` → 201; `checkIn` yesterday → 400 `checkIn`, today → 201. "Today" is `today` of `GET /api/info`; the room for today / 29 February is a free one from `GET /api/rooms/availability`. `test_booking_update_fields.py`, PUT and PATCH: `checkOut` before `checkIn`, 31 nights, 30 February, `checkIn` yesterday → 400, booking unchanged; PATCH of one field against the stored ones: only `checkIn` after the stored `checkOut`, only `checkOut` → 31 nights → 400 (field not checked) | `checkIn` far in the future (no upper limit is stated); the UTC day boundary | P1 |
| **BR-03** capacity | ✅ | 3 guests in standard → 400. `test_booking_fields.py`: `guests` 0, `"2"`, `1.5`, `null` → 400 `guests`; per category from `data/rooms.py` capacity → 201, capacity + 1 → 400 `guests` (standard 2 / 3, deluxe 3 / 4, suite 4 / 5). PUT and PATCH: capacity + 1 → 400 `guests`, booking unchanged; PATCH of only `roomNumber`: suite with 4 guests → standard → 400 (field not checked) | PUT moving to a smaller category together with `guests` | P2 |
| **BR-04** no overlap | ✅ | `test_booking_overlap.py`, booking A (anna) vs B (mark): same period, partial left / right, inside, outside → 409 `BOOKING_OVERLAP`; touching before / after → 201; A cancelled → 201; A confirmed → 409; same dates in another room → 201; anna's own duplicate → 409; PATCH dates, PUT, PATCH `roomNumber` into an overlap → 409, B unchanged; PUT of A onto its own dates and PATCH overlapping its own old period → 200 (excludes itself); availability hides the booked room (same period and partial left / right, inside, outside), shows it for touching periods and after cancel | PATCH of only `checkIn` or only `checkOut`; admin moving someone's booking into an overlap; two parallel creates of the same slot (race) | **P1** |
| **BR-05** server price | ✅ | `test_booking_price.py` (expected price from the §3 table in `data/rooms.py`, not from the API): create in boundary rooms 1, 30, 31, 45, 46, 50 with 1 / 3 / 30 nights → `nights`, `totalPrice`, `pending`; client-sent `totalPrice`, `nights`, `status` ignored on POST, PUT and PATCH (PATCH together with `notes`), checked in the response and a read-back; recalculation after PATCH of dates (only `checkOut`, both dates), PATCH `roomNumber` across categories (standard→deluxe, deluxe→suite, suite→standard), PUT (room and length) — response and read-back. Read-backs compare `totalPrice` as a number: its type belongs to the #1 tests. `test_statistics.py`: a price change of a confirmed booking changes `totalRevenue` | PATCH of only server fields (Q5); `totalPrice` type in every response, not only `GET /{id}` (**#1**) | P1 |
| **BR-06** status transitions | ✅ | `test_booking_status.py`: allowed pending→confirmed (admin), pending→cancelled and confirmed→cancelled (owner) → 200, new status in the response and in a later GET; all 6 forbidden transitions, same status included (admin) → 409 `INVALID_STATUS_TRANSITION`, status unchanged; `"archived"` and empty body → 400 `VALIDATION_ERROR` with `status` in `details` | user confirms own booking: blocked by open question 2; status change of someone else's booking → 404 is part of BR-08 | **P1** |
| **BR-07** cancelled is frozen | ✅ | `test_booking_cancelled.py`: PUT (full body, same slot, new `notes`) and PATCH `notes` on a cancelled booking → 409 `BOOKING_CANCELLED`, GET shows the booking unchanged; control: PATCH `notes` on pending and confirmed → 200 | PATCH of other fields (dates, room, guests) on a cancelled booking | **P1** |
| **BR-08** data access | ✅ | `test_access_matrix.py`: mark → GET / PUT / PATCH / status of anna's booking → 404 `NOT_FOUND`, booking unchanged; admin → 200 and the change is visible in a read-back. `test_data_access.py`: anna's list holds only her bookings (`ownerId` = id from `/auth/me`, mark's booking absent); admin finds anna's booking by a unique `name`, mark gets an empty page; mark's 404 for anna's booking equals the 404 for a non-existent id (same `error` except the id in `message`) | list pagination beyond page 1 for the ownership check; other filters (`status`, `roomNumber`, dates) under BR-08; reports (Q3) | **P1** |
| **BR-09** physical delete | ✅ | `test_access_matrix.py`: owner (anna) → 403 `FORBIDDEN` on her own booking, booking still exists; other (mark) → 403 or 404 accepted (Q1), actual answer is 403 on 3.0.0 and 3.1.0-rc, booking still exists; admin → 204 and a read-back GET → 404. `test_bookings_db.py::test_deleted_booking_is_removed_from_db`: after 204 the document is absent in MongoDB of the tested build (database name from `GET /api/info`) — catches **#6**. `test_statistics.py::test_deleted_booking_is_not_counted` (separate from #6): a deleted confirmed booking leaves `total`, its status, category and `totalRevenue` of anna and admin — fails on 3.1.0-rc (new defect, section 7) | not counted in reports (§7) | P2 |
| **BR-10** statistics | ✅ | `test_access_matrix.py`: `scope` — anna and mark `own`, admin `all`; 401 without a token or with an invalid one. `test_statistics.py` compares snapshots before / after (`utils/statistics.py`; every field not named must stay the same) for anna and admin: create in each category → `total` +1, `pending` +1, category +1, revenue unchanged; pending→confirmed → statuses move, revenue + price; confirmed→cancelled → revenue − price; pending→cancelled → revenue unchanged; PATCH dates of a confirmed booking → revenue changes by the price difference; anna's booking does not change mark's statistics and changes admin's; delete (BR-09, **#20**); consistency (user and admin): `total` = sum of `byStatus` = sum of `byCategory`; after the test deletes its own booking, `total` = `total` of `GET /api/bookings` (BR-09, **#20**) | admin confirms / cancels a booking of mark — the same rules, another owner; statistics after PUT moving a confirmed booking to another category | P2 |
| **BR-11** unified errors | ⚠️ | `VALIDATION_ERROR` on login and booking create; every rejected field of POST, PUT and PATCH in `test_booking_fields.py` and `test_booking_update_fields.py` (`assert_error`: `ErrorResponse`, `VALIDATION_ERROR`, the field in `details` where the specification names it; POST catches **#2**); `test_booking_length_boundaries` (400 via `assert_error`); one contract check (catches **#2**); automatic contract check of every response inside the API clients; `assert_error` in the access matrix: 401 `UNAUTHORIZED` on `/auth/me`, every bookings operation and `/statistics`, 403 `FORBIDDEN` and 404 `NOT_FOUND` on bookings; 409 `BOOKING_OVERLAP`, `INVALID_STATUS_TRANSITION`, `BOOKING_CANCELLED` (BR-04, BR-06, BR-07) | `ErrorResponse` for 401 / 404 on reports; 400 / 404 on `/rooms/{n}`; 400 on rooms filters and register; 409 `EMAIL_ALREADY_REGISTERED`, `REPORT_NOT_READY` | **P1** |

## 3. Other requirements

| Area | Status | Covered now | Missing (test ideas) | Prio |
|---|---|---|---|---|
| §4 Field rules | ✅ | `test_booking_fields.py`: `name` 1 / 101 chars → 400 `name`, 2 / 100 → 201; invalid `email` (no `@`, no local part, no domain, a space, two `@`) → 400 `email`; `notes` 500 → 201, 501 → 400 `notes`, omitted → `""` (response and read-back); each required field omitted → 400 with that field; `email` + `checkOut` and all six omitted → every field named. `test_booking_update_fields.py`: PUT without a required field → 400 with that field; `PATCH {}` → 400; controls: PUT without `notes` → `notes` becomes `""`; PATCH of `guests` leaves every other field (except `updatedAt`) as it was | `name` of spaces only, non-ASCII length; borderline e-mails (`a@b`, quoted local part); `notes: null` (Q8 – Q10) | P3 |
| §6 Search, sort, pagination | ❌ | — | each filter; filters combined with AND; every `sort` field and `-` prefix; default `-createdAt`; `page` / `limit` bounds (limit 1–100); `total` / `totalPages`. Use **pairwise** for combinations | P3 |
| §7 Reports (async) | ❌ | — | POST → 202 `processing`; polling until `ready`; download before ready → 409 `REPORT_NOT_READY`; CSV header and rows; content follows BR-08; `filters.status` | P3 |
| §8 Auth | ⚠️ | admin / user login; wrong password → 401; missing password → 400; `test_access_matrix.py`: no token and an invalid token → 401 `UNAUTHORIZED` on `/auth/me`, every bookings operation and `/statistics`; `GET /api/auth/me` → 200 with the `email` and `role` of the token's user (anna, mark, admin) | expired or tampered (valid signature, changed payload) token → 401; register → 201, password never returned; duplicate email → 409; register field rules (password 8–64) | P2 |
| Rooms | ⚠️ | `GET /api/rooms/availability` (in `test_booking_overlap.py`, contract checked by `RoomsApi`): booked room hidden, touching periods and a cancelled booking do not hide it | list and filters (`category`, `minCapacity`, `maxPrice`); `/rooms/12` → 200; `/rooms/0` → 400; `/rooms/51` → 404; availability: `guests` / `category` filters, `nights` and `totalPrice`, invalid period → 400 | P3 |
| §9 Service | ❌ | — | smoke: `/health` 200, `/ready` 200 + `database: up`, `/api/info` fields | P3 |
| DB layer | ⚠️ | created booking saved; delete by admin removes the document (BR-09, **#6**) | update persisted in MongoDB (recalculated price is checked through the API read-back only) | P2 |

---

## 4. Access matrix (expected status codes)

Booking `{id}` belongs to anna. Automated in `tests/test_access_matrix.py` for `/auth/me`, all bookings operations and `/statistics`, with an extra column "invalid token" (→ 401 everywhere) and a fresh pending booking of anna per case. Service, rooms and reports rows are not in the matrix yet.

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

1. **DELETE of someone else's booking by a user:** `403` (BR-09: "user receives 403") or `404` (BR-08: do not reveal existence)? The documents conflict; the automated matrix accepts both and checks that the booking is not deleted. Actual behaviour: 3.0.0 → `403 FORBIDDEN`, 3.1.0-rc → `403 FORBIDDEN`.
2. **Can a user confirm their own booking** (`pending → confirmed`)? BR-06 does not restrict transitions by role; in a real hotel confirmation is usually an admin action.
3. **Reports of another user / admin:** not stated explicitly. Assumed by analogy with BR-08: other user → 404, admin → 200.
4. **A cancelled booking moved onto occupied dates:** `409 BOOKING_CANCELLED` (BR-07) or `409 BOOKING_OVERLAP` (BR-04)? The specification does not define the order of checks; no test until it is answered.
5. **PATCH with only server fields** (`{"totalPrice": 1}`, `{"status": "confirmed"}`): `BookingPatch` has `minProperties: 1` and allows extra fields, BR-05 says the values are ignored — is it `200` without changes or `400` ("at least one field is required" means an updatable field)? Not tested; the PATCH tests send the server field together with `notes`.
6. **Do `total` and `byCategory` count cancelled bookings?** BR-10 only says "number of bookings". The tests assume yes: the `Statistics` example in `openapi.yaml` has total 18 = 7+8+3 (by status, cancelled included) = 9+6+3 (by category). If the answer is "active only", the cancel tests and the consistency tests need a change.
7. **Does `GET /api/bookings` `total` have to equal statistics `total`?** Not stated directly; it follows from BR-09 (a deleted booking is neither returned by the API nor counted) and BR-10 (`total` — number of bookings visible in the scope). `test_statistics_total_matches_booking_list_after_delete` relies on this; it deletes a booking first, so a soft-deleted booking counted by statistics (#20) always shows up.
8. **Which field is named when a value is valid alone but breaks a rule with other fields?** 31 nights; PATCH of only `checkIn` after the stored `checkOut` (`checkIn` or `checkOut`?); PATCH of only `roomNumber` into a room too small for the stored `guests` (`roomNumber` or `guests`?). The tests check status and code only.
9. **Order of checks: `400` or `409` when the request is invalid and also overlaps** (e.g. `checkIn` yesterday in a room booked today)? Not defined. The tests take a free room from `GET /api/rooms/availability`, so the answer is not needed; a booking that ends today in that room would still overlap `[yesterday, tomorrow)`.
10. **Empty, `null` and omitted values.** Is `""` / `null` in a required field "missing" or "wrong format"? Both are `400` with the same field, so the tests do not care (3.1.0-rc reports `checkIn is required` for `""` and `null`). Not defined for the optional `notes: null` (`""` or `400`?) and for `PATCH {}`: which `details.field` (3.0.0 / 3.1.0-rc: `body`, not a field of the booking) — the test checks the code only.
11. **What is a "correct e-mail" and what is a "character" in `name`?** `format: email` allows forms that look wrong (quoted local part, no TLD); length is not defined for non-ASCII text or emoji; leading / trailing spaces are not said to be trimmed. The tests use only clearly invalid e-mails and ASCII names.

## 6. Test design principles

- Contract check on the operation under test; read-back GETs used only to verify a business rule skip it — the GET contract is owned by dedicated tests. One defect should fail as few tests as possible (defect localization).
- All violations, not the first one: the contract check collects every schema error of a response (`iter_errors`) in a deterministic order (by location, then message), so a new violation next to a known one is not lost. The same error of several array items is reported once as `items/*` with the number of items; different errors are never merged. Violations are kept as structured data (`Violation`), and an explicit `assert_matches_openapi` raises `ContractViolation` (an `AssertionError` with `violations`) listing all of them; `assert_error` lists every `ErrorResponse` error too. Formats are validated, `date-time` included (`rfc3339-validator`).
- Behaviour first, contract second: API clients record contract violations instead of failing at once; a test first reports the broken business rule, and the violations are shown after it as a "Contract violations" section (or fail the test when all its own checks pass). One contract defect therefore cannot hide another defect, as #1 used to hide the BR-08 read leak.
- Known defects are expected, not ignored: on a build listed in `tests/known_defects.yaml` a registered test becomes xfailed only if (a) the primary cause of its failure is known — its exception matches the entry's `match`, or the test failed on the contract alone and one of those violations matches the entry's `contract` — and (b) every contract violation collected in the test is explained by the `contract` patterns of some entry active on this build. A known violation in the "Contract violations" section never explains a failure of the test's own check — otherwise a new defect that also trips a known contract violation would hide under the old issue number. (a) not met → failed "failure is different — investigate"; (b) not met → failed "new contract violation next to known defect #N" with the unexplained violations; a pass fails strictly with "looks fixed" — the signal to close the issue and remove the entry. No test is changed to fit a defect.
- Data isolation: every created booking is removed automatically through the cleanup registry, and every test gets its own non-overlapping slot (room + dates). Tests that need intentional conflicts (BR-04) reserve a whole 32-day window in 1–2 rooms (`reserve_window`); no other slot of the run touches those rooms in that window. A slot in a given room or category (`room_slot`, `rooms_slot`, `category_slot`, rooms 1–50) is a cell of the same grid in rows −1, −2, … (windows before the base date), so it never meets `next_slot` / `reserve_window` (rows ≥ 0).
- Expected values from the documents, not from the server: prices, capacity and room ranges come from one table (`data/rooms.py`, REQUIREMENTS §3), never from `GET /api/rooms`.
- Statistics by difference: a test takes snapshots of `GET /api/statistics` before and after its action and states the expected change of each field (`StatisticsWatch`); a field not named must not change. On a mismatch the message lists every field of every viewer: field, before, after, expected, actual change. Absolute numbers depend on training data and other runs. The suite runs sequentially, so nothing else changes the statistics between two snapshots.

## 7. Known defects found by the suite

The machine-readable registry is `tests/known_defects.yaml` (plugin `tests/known_defects.py`, deferred contract check — `tests/contract_check.py`): issue, title, url, builds, the node ids of the tests that catch the defect (an id with `[parameters]` is one case; an id without them covers every parameter of the test — used only for a function whose every parameter fails for this cause, e.g. the 12 rejection functions of `test_booking_fields.py` in #2; a test may be in one entry as a whole and in another entry by the exact id of one parameter; an id that matches no collected test, whole or exact, is still reported as a warning) and two kinds of patterns (each a regex or a list of regexes, any of them may match; at least one kind is required): `match` — the primary cause of the failure, checked against the test's exception text only; `contract` — the contract violations the defect causes, checked against each violation's text (`Contract <operation>: <problem>` and the `<METHOD> <URL> -> <status>` line, without the body). The build version is read once per run from `GET /api/info`; on a listed build a test becomes xfailed only under the two conditions of section 6, otherwise it stays failed with "failure is different" or "new contract violation next to known defect #N"; a pass fails as "looks fixed", and the terminal summary shows a per-issue table (xfailed / unexpected / new / fixed). Other builds are not affected; `--no-known-defects` or `KNOWN_DEFECTS=off` turns the registry off. A new failure gets a registry entry only after its issue is filed; until then it stays red.

Contract violations per defect on 3.1.0-rc (`--no-known-defects`):

| Issue | `contract` (violations the defect causes) | `match` (primary cause) |
|---|---|---|
| #1 | `GET /api/bookings/{id}` → 200: `totalPrice: '160.00' is not of type 'number'` | `test_get_booking_by_id`: the one-line `Differing items` diff of `totalPrice` |
| #2 | `POST /api/bookings` → 400: `<root>: 'error' is a required property` and `<root>: Additional properties are not allowed ('message' was unexpected)` | `assert_error`: `Body does not match ErrorResponse (2 error(s))` with exactly these two errors |
| #3 | `POST /api/bookings` → 201: `nights: 0 is less than the minimum of 1` | `Expected status 400` … `-> 201` with `"nights":0` |
| #6 | none: `204` has no body | `Booking <id> is still in MongoDB after DELETE -> 204: {…, 'deleted': True…}` |
| #10 | none: the 201 / 200 bodies are valid `Booking` | `Expected status 409` … `-> 201` (POST) or `-> 200` (PATCH / PUT) |
| #12 | none of its own; the #1 violation in the section is explained by the #1 entry | `Expected status 404` … `GET … -> 200` |
| #13 | `GET /api/bookings` → 200: `items/*: 'createdAt' is a required property (N items)` | none: the tests fail on the contract alone |
| #20 | none: the `Statistics` bodies are valid | delete test: exactly 8 lines — anna and admin, `total`, `byStatus.confirmed`, `byCategory.suite` (change −1) and `totalRevenue` (change −price) all with `actual change +0`; list test: `Statistics total is greater than GET /api/bookings total` (any numbers). Another delta, another field, one viewer only or "less than" do not match |

| Issue | Build | Rule | Caught by |
|---|---|---|---|
| [#1](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/1) `totalPrice` is a string in `GET /api/bookings/{id}` | 3.1.0-rc | BR-05, contract | `test_booking_by_id_matches_schema`, `test_get_booking_by_id`, `test_get_booking` [owner, admin] |
| [#2](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/2) booking validation errors ignore `ErrorResponse` — `POST` only: `PUT` / `PATCH` 400 bodies are valid | 3.1.0-rc | BR-11 | `test_validation_error_contract`, `test_invalid_field_is_rejected` ×3, `test_booking_length_boundaries[31-400]`; `test_booking_fields.py` — every rejection function as a whole (42 cases: BR-01, BR-02, BR-03, §4) |
| [#3](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/3) `checkOut == checkIn` accepted | 3.1.0-rc | BR-02 | `test_booking_length_boundaries[0-400]` |
| [#6](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/6) DELETE keeps the document in MongoDB (soft delete) | 3.1.0-rc | BR-09 | `test_deleted_booking_is_removed_from_db` |
| [#12](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/12) user reads someone else's booking — mark `GET /api/bookings/{anna's id}` → 200 with the booking (PUT / PATCH / status still → 404) | 3.1.0-rc | BR-08 | `test_get_booking[GET-booking/other]`, `test_foreign_booking_looks_like_missing_one` (the test reports `Expected status 404 … -> 200`; #1 is listed in the "Contract violations" section) |
| [#13](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/13) `GET /api/bookings` items have no `createdAt` (required by `Booking`); `GET /api/bookings/{id}` has it | 3.1.0-rc | contract | `test_list_bookings` [owner, other, admin], `test_user_list_contains_only_own_bookings`, `test_name_filter_respects_owner` (their BR-08 checks pass: no leak through the list) |
| [#20](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/20) `GET /api/statistics` counts deleted bookings: after `DELETE` → 204 `total`, `byStatus`, `byCategory` and `totalRevenue` stay the same for the owner and admin; statistics `total` > `total` of `GET /api/bookings`. Related to #6 (the soft-deleted document is what gets counted), but a separate visible symptom | 3.1.0-rc | BR-09, BR-10 | `test_deleted_booking_is_not_counted`, `test_statistics_total_matches_booking_list_after_delete` [user, admin] |
| [#10](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/10) partial overlap is accepted (only an identical period → 409), on create, PATCH and PUT; availability is not affected (`test_availability_hides_partially_overlapping_room` passes) | 3.1.0-rc | BR-04 | `test_overlapping_booking_is_rejected` [partial-left, partial-right, inside, outside], `test_moving_booking_into_overlap_is_rejected` [patch-dates, put-dates] |


## 8. Enablers (needed before the suite grows)

| Enabler | Why | Status       |
|---|---|--------------|
| Collision-free test data | random room + random dates may overlap (BR-04 → 409) once there are hundreds of tests or a parallel run | Done (PR #5) |
| Error assertion helper | `KeyError: 'error'` hides the real body; one helper should check status, `ErrorResponse` and `code` and print the body on failure | Done (PR #5) |
| Contract check in the API client | every response is validated against `openapi.yaml` automatically | Done (PR #7) |
| Fixtures for mark and an anonymous client | needed by BR-08 and the access matrix | Done (PR #5) |
| Date windows for intentional conflicts | BR-04 tests place several bookings into one room on purpose; `reserve_window` gives them a room × 32-day window no other slot of the run can touch | Done (this branch) |
| Room table and slots in a given room / category | BR-05 / BR-10 need deluxe and suite rooms and exact boundary rooms; `data/rooms.py` (§3) and `room_slot` / `rooms_slot` / `category_slot` in the same grid | Done (this branch) |
| `@pytest.mark.br("BR-xx")` markers | traceability: run or report by rule | Done (PR #5) |
| One source for the Booking schema | `schemas/booking.json` duplicated the OpenAPI schema; removed, tests use `components.schemas.Booking` | Done (PR #7) |
