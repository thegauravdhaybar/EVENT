# Batch 10: one sign-up for everyone + locations app

Two changes in one delivery:

1. **One registration.** Everyone signs up the same way and is a customer. A customer can
   **apply to become a supplier**. The account is then labeled `SUPPLIER` and **keeps every
   customer feature**, so in the app a supplier can switch to the customer view, browse and order.
   A supplier can never pick, or get a lead for, **their own listing on their own request**.
2. **Locations app.** `State`, `City` and `Pincode` moved from `events` into a new `locations` app.
   **No data moves and no table changes.** The tables keep their names, and every URL stays the same.

5 migrations, all safe to run on a live database. 1 new API (`auth/register/`). The 2 old sign-up
URLs (`auth/register/customer/`, `auth/register/supplier/`) are **removed** (no app uses them yet).

```
python manage.py migrate
```

## 1. One sign-up, apply as a supplier

```
1. POST auth/register/otp/send/     {"email"}              -> code emailed           (same as batch 9)
2. POST auth/register/otp/verify/   {"email", "otp"}       -> {"otp_token"}          (same as batch 9)
3. POST auth/register/              {"email", "password", "otp_token", "phone"?, "full_name"?}
                                                          -> account, role CUSTOMER, customer profile made
--- later, logged in, "Become a supplier" ---
4. POST supplier/profile/           {"business_name", "city_id", "pincode", "owner_name"?, "address"?, "about"?}
                                                          -> supplier profile PENDING, account role SUPPLIER,
                                                             + "user" and "tokens" (new access + refresh)
5. KYC upload, admin approval, plan, listings             (unchanged)
```

- **`auth/register/`** is the only sign-up URL. It always makes a CUSTOMER (a `role` sent in the body is
  ignored). `auth/register/customer/` and `auth/register/supplier/` were removed and now answer 404.
  Removed code: the 2 URL entries in `accounts/urls.py`, `CustomerRegisterAPIView` and
  `SupplierRegisterAPIView` in `accounts/views.py`, and the `role` argument of `services.register_user()`.
- **Applying** reuses `POST supplier/profile/`. Any logged-in customer may call it now; before, only
  SUPPLIER accounts could. It:
  - creates the supplier profile with status `PENDING` (admin reviews it as before),
  - sets `user.role = SUPPLIER`,
  - sends admins a notification (`kind: "supplier.applied"`, `data.supplier_id`),
  - returns the profile plus `user` and `tokens`. The app should replace its saved tokens, because the
    role is inside the token. Old tokens keep working too, because permissions read the role from the database.
  - answers 409 when the user already applied.
- `GET/PATCH supplier/profile/`, KYC, listings, leads, plans and payments still need the SUPPLIER label.
  A customer who has not applied gets 403 there, so the app can show "Become a supplier".
- **The user object** (login, `auth/me/`, register) has 3 new fields:
  - `is_customer`: true for CUSTOMER and SUPPLIER
  - `is_supplier`: true for SUPPLIER
  - `supplier_status`: `null` (never applied), `PENDING`, `APPROVED`, `REJECTED` or `BLOCKED`

## 2. A supplier is also a customer

- `IsCustomer` (`common/permissions.py`) now allows **CUSTOMER and SUPPLIER**. Every `customer/...` API
  works for a supplier account: profile, event requests, reviews, notifications and support. A blocked
  or rejected supplier keeps the customer side.
- **Own request rule.** When a supplier orders as a customer:
  - picking their own listing as `preferred_listing_id` gives 400 `errors.preferred_listing_id`
    ("You cannot choose your own listing.")
  - `admin/requests/suggest-suppliers/` leaves out the customer's own listings, and
    `admin/requests/send-to-suppliers/` refuses them (400). So they can never get a lead,
    a connection or a review on their own request.
- **Support tickets** follow the side of the app they were opened from, not the account. Tickets opened
  under `customer/support/...` are saved as role CUSTOMER and only show under `customer/support/...`.
  The same holds for `supplier/support/...`. A ticket from a review ("not delivered") is always CUSTOMER.
- **Notifications** belong to the user, so a supplier sees the same inbox under `customer/notifications/...`
  and `supplier/notifications/...`. Filter by `kind` in the app if you want each view to show only its own.
- **Housekeeping** for a supplier now also closes their past customer requests.
- **Admin exports:** a supplier's name in the users export comes from their customer profile if one is set.
- **Admin counts** (dashboard "customers" / "suppliers") still count by label. "customers" means accounts
  that have not applied as a supplier.

### Migration `accounts/0007_batch10_supplier_customer_profiles`
Every existing supplier account gets a customer profile, if it has none. The supplier profile's owner
name, city, address and pincode are copied in as a starting point. Going back leaves those profiles in place.

## 3. Locations app

| Before | Now |
|---|---|
| `events.models.State / City / Pincode` | `locations.models.State / City / Pincode` |
| `events.models.pincode_validator`, `PINCODE_REGEX` | `locations.models...` |
| `events/locations.py` | `locations/services.py` |
| `events/india_post.py`, `events/india_states.py` | `locations/india_post.py`, `locations/india_states.py` |
| `events/management/commands/load_pincodes.py` | `locations/management/commands/load_pincodes.py` (same command) |
| location views, serializers, URLs in `events/` | `locations/views.py`, `serializers.py`, `urls.py` |
| shared admin CRUD base views in `events/views.py` | `common/admin_crud.py` (used by both apps) |

- **URLs are unchanged** (`catalog/states/`, `catalog/cities/search/`, `catalog/pincodes/lookup/`,
  `admin/catalog/{states,cities,pincodes}/...`), so the apps and the admin panel need no change.
- **Tables are unchanged.** The models set `db_table` to the old names (`events_state`, `events_city`,
  `events_pincode`). Every foreign key from profiles, requests and listings keeps pointing at the same rows.
- The migrations are "state only" (`SeparateDatabaseAndState`): Django is told the models moved, and
  no SQL is run on these tables:
  - `locations/0001_initial`: takes the 3 models and renames their content types from `events` to `locations`
    (permissions and the admin audit log follow)
  - `accounts/0008`, `event_requests/0004`, `listings/0002`: point the city links to `locations.City`
  - `events/0004`: drops the 3 models from the events app (the tables stay)
- Tested on a database seeded with `seed_demo`: migrate forward, migrate back to batch 9, and forward
  again. Nothing was lost.
- `events/0003_batch7_location_master` now imports `locations.india_states` (the file moved). The migration
  itself is unchanged.

## Frontend changes

- **Mobile app (one app for both):** sign-up calls `auth/register/`. Add "Become a supplier", which opens
  the business profile form and sends `POST supplier/profile/`, then saves the new `tokens`. When
  `user.is_supplier` is true, show a "Switch to customer / supplier view" toggle. Use `supplier_status`
  for the review banner. See `accounts/ui_instructions/customer.txt` (new "ONE APP, ONE ACCOUNT" section)
  and `supplier.txt` (sections 1-3).
- Remove "Please use the supplier app / customer app" checks on login.
- Admin panel: nothing changes. There is a new notification kind, `supplier.applied`.

## Tests

- New `scripts/test_batch_10.py` (26 tests): register, old URLs give 404, apply (role, tokens, 409, bad form, admin
  notified, admin cannot apply), supplier on customer APIs, ticket sides, own-listing rules, locations
  app models, tables, links and URLs.
- Changed old tests that expected the old rule:
  - `test_batch_1`: a supplier may now open `customer/profile/`
  - `test_batch_3`: a supplier may now search `customer/requests/` (sees only their own)
  - `test_batch_1`, `test_batch_5`, `test_batch_9`: sign up through `auth/register/`. The old "supplier can
    register" tests now check that sign-up always makes a CUSTOMER, and the end-to-end flow applies with
    `POST supplier/profile/`. The public URL list has `auth/register/` in place of the 2 old URLs.
  - Imports changed from `events.models` to `locations.models` in the test scripts
- `python scripts/test_all.py`: **383/383 passed** (batches 1-10).

## Installing from the zip

Copy the files over the project, then **delete these 4 old files** (they moved to `locations/`):

```
events/locations.py
events/india_post.py
events/india_states.py
events/management/commands/load_pincodes.py
```

Then run `python manage.py migrate` and `python scripts/test_all.py`.
If you use Git, `git apply batch10.patch` does the moves and deletes for you.

## Files

New: `locations/` (app, models, services, views, serializers, urls, migrations, load_pincodes command),
`common/admin_crud.py`, `accounts/migrations/0007_*`, `0008_*`, `event_requests/migrations/0004_*`,
`listings/migrations/0002_*`, `events/migrations/0004_*`, `scripts/test_batch_10.py`, this file.

Moved: `events/locations.py`, `india_post.py`, `india_states.py`, `load_pincodes.py` (see the table above).

Changed: `common/permissions.py`, `accounts/` (services, views, serializers, urls, models, ui_instructions),
`support/` (urls, views, services), `reviews/services.py`, `event_requests/` (services, views, models, serializers),
`listings/` (models, serializers, views), `events/` (models, views, serializers, urls, seed_catalog,
0003 migration import), `config/` (settings, urls, housekeeping), `adminpanel/` (exports, seed_demo),
test scripts, README.
