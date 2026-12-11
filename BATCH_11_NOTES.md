# Batch 11: venue type

Event requests can now say **what kind of venue** it is (Banquet hall, Lawn, Hotel, Farmhouse...).

- **Admin-managed master.** Admin creates every venue type. **Nothing is seeded**, so the list is
  empty until admin adds some.
- **Optional on the event request.** Customers and admin may set it, change it or clear it (`null`).
  Submitting does **not** need a venue type.
- **Listings and search lists are not changed.**

2 migrations, both safe on a live database (1 new table, 1 new nullable column; existing requests
get `venue_type = null`). 6 new APIs. 6 existing APIs plus 1 CSV export gain an optional field;
nothing is removed or renamed, so current apps keep working.

```
python manage.py migrate
python scripts/test_batch_11.py      # or python scripts/test_all.py
```

## 1. New model

| Model | Fields |
|---|---|
| `events.VenueType` | `name` (unique), `icon`, `sort_order`, `is_active`, `created_at`, `updated_at`; ordered by `sort_order`, `name` |
| `event_requests.EventRequest` | + `venue_type` (FK to `VenueType`, null allowed, `PROTECT`) |

Migrations: `events/0005_batch11_venue_type`, `event_requests/0005_batch11_venue_type`.

## 2. New APIs (6)

Same pattern as event types (shared views in `common/admin_crud.py`, every admin change in the audit log
as `venue_type.create / update / delete`).

| API | Who | Body / result |
|---|---|---|
| `GET catalog/venue-types/` | public | `[{"id", "name", "icon", "sort_order"}]`, active only |
| `GET admin/catalog/venue-types/` | admin | all, with `is_active`, `created_at`, `updated_at` |
| `POST admin/catalog/venue-types/create/` | admin | `{"name"*, "icon", "sort_order", "is_active"}` -> 201 |
| `POST admin/catalog/venue-types/detail/` | admin | `{"id"}` |
| `POST admin/catalog/venue-types/update/` | admin | `{"id", ...changed fields}` |
| `POST admin/catalog/venue-types/delete/` | admin | `{"id"}`; 409 while a request uses it (set `is_active=false` instead) |

A name already used (any letter case) gives 400 `errors.name`.

## 3. Changed APIs (6 + CSV)

| API | Change |
|---|---|
| `POST customer/requests/create/` | accepts optional `venue_type_id` (null allowed) |
| `POST customer/requests/update/` | accepts optional `venue_type_id`; `null` clears it (DRAFT only, as before) |
| `POST customer/requests/detail/` | returns `"venue_type": {"id", "name"}` or `null` (so do create, update, submit, cancel, confirm, items/*, which return the same full request) |
| `POST admin/requests/update/` | accepts optional `venue_type_id`; `null` clears it |
| `POST admin/requests/detail/` | returns `"venue_type": {"id", "name"}` or `null` |
| `POST supplier/leads/detail/` | returns `"venue_type": "Banquet hall"` or `null` |
| `POST admin/exports/requests/` | new `venue_type` column, right before `venue_pincode` |

`venue_type_id` must be an active venue type, otherwise 400 `errors.venue_type_id` "Choose an active venue type.".
Request cards in the search lists (customer, admin) and listings are unchanged.

## 4. Files

- `events/`: `models.py`, `serializers.py`, `views.py`, `urls.py`, `migrations/0005_batch11_venue_type.py`,
  `ui_instructions/admin.txt`, `ui_instructions/customer.txt`
- `event_requests/`: `models.py`, `serializers.py`, `views.py`, `migrations/0005_batch11_venue_type.py`,
  `ui_instructions/customer.txt`, `ui_instructions/admin.txt`, `ui_instructions/supplier.txt`
- `adminpanel/`: `exports.py`, `ui_instructions/admin.txt`
- `scripts/test_batch_11.py` (new, 13 tests), `scripts/test_all.py` (runs batch 11 too)
- `README.md`, `BATCH_11_NOTES.md`

## 5. App changes

- **Admin panel:** new "Venue types" master screen (same as Event types). Request detail / edit shows a
  venue type dropdown (optional, with a "None" choice).
- **Customer app:** optional "Venue type" picker on the event form from `GET catalog/venue-types/`;
  hide it while the list is empty.
- **Supplier app:** show the venue type on the lead page when it is not null.

## 6. Tests

`python scripts/test_all.py`: **396/396 passed** (batches 1 to 11, MySQL-compatible MariaDB, Django 6.1.3).
