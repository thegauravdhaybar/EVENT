# Batch 7: location master (State -> City -> Pincode), addresses, site-wide location filter

Same rules as before: Serializer + APIView, #A/#S/#C marks, no ids in URLs, everything
under `/api/v1/`, slim `common/`, audit log for admin changes. Everything stays in the
existing `events` (catalog) app; no new app.

**23 new APIs**, plus existing APIs extended (listed below). **3 migrations**, none lose data.

## 1. Models
| Model | Change |
|---|---|
| `events.State` (new) | `name`, `code` (GST short code, MH), `gst_code` (2 digits, 27), `is_active` |
| `events.City` | `state` text -> link to `State` (unique name per state) |
| `events.Pincode` (new) | `code` (6 digits), `city`, `area_name` (post office / locality), `is_active` |
| `event_requests.EventRequest` | + `venue_address`, `landmark`, `venue_pincode` (`venue` stays = place name) |
| `accounts.CustomerProfile` | `city` text -> link to `City` (optional), + `pincode` |
| `accounts.SupplierProfile` | `city` text -> link to `City` (required in the API), + `pincode` |

### Migrations (existing data is kept)
- `events/0003_batch7_location_master`: each distinct city state text becomes a `State`
  (known Indian states get their real code + GST code; unknown text gets a made-up code admin can edit).
  Every city is linked to its state.
- `accounts/0005_batch7_profile_location`: profile city text is matched to a `City` by name
  (case ignored). If it does not match, the link stays empty and the old text is kept at the
  end of the address as `City: <text>`, so admin can fix it (admin supplier search shows `city_id: null`).
- `event_requests/0003_batch7_venue_address`: adds the 3 venue fields.
- All three also run backwards (`migrate events 0002` etc.). Tested both ways on MariaDB.

## 2. Public dropdown APIs (3, no login)
| Method + URL | Purpose |
|---|---|
| GET `catalog/states/` | first dropdown |
| POST `catalog/cities/search/` `{"state_id", "search", "page_size" (max 500)}` | second dropdown |
| POST `catalog/pincodes/lookup/` `{"pincode"}` | fill state + city from a pincode (`found: false` is not an error) |

`GET catalog/cities/` still works and now also returns `state_id` and `state_code`.

## 3. Admin (20 APIs)
| Screen | URLs |
|---|---|
| States (8) | `admin/catalog/states/` (GET list), `create/ detail/ update/ delete/`, `bulk-insert/ csv-upload/ csv-sample/` |
| Cities (4 new) | `admin/catalog/cities/search/`, `bulk-insert/ csv-upload/ csv-sample/` (create/update now take `state_id`) |
| Pincodes (8) | `admin/catalog/pincodes/search/ create/ detail/ update/ delete/`, `bulk-insert/ csv-upload/ csv-sample/` |

**Bulk insert / CSV upload:**
- `csv-sample/` (GET) downloads a CSV with the right columns and 2 example rows.
- `csv-upload/` takes the file (multipart, UTF-8, Excel files are fine, max 10 MB); `bulk-insert/`
  takes the same columns as JSON `{"rows": [...]}`.
- Rows are **added or updated** (state by code, city by name + state, pincode by pincode + city + area).
- Every row is checked first. **If any row is wrong, nothing is saved** and the 400 answer lists
  every bad row with its row number and field. `dry_run: true` checks and counts without saving.
- Max 25,000 rows per upload, rate limit `THROTTLE_UPLOADS` (20/minute), every import goes in
  the audit log (`states.bulk`, `cities.bulk`, `pincodes.bulk`).
- Order: states, then cities, then pincodes (a pincode row names an existing city).

## 4. Addresses and pincode
- **Event request:** `venue` (place name), `venue_address`, `landmark`, `venue_pincode`.
  Optional while DRAFT, but **`venue_pincode` is required to submit**. Admin `requests/update/` can edit all four.
- **Supplier lead page:** shows place name, city, state and pincode. The full address and landmark
  appear only after admin connects (inside `connection`), like the customer's contact.
- **Profiles:** `city_id` + `pincode` in, and `city`, `city_id`, `state`, `state_id`, `state_code`,
  `pincode` out. Suppliers must send `city_id` and `pincode` when creating the profile.
- **Pincode check:** 6 digits, first one not 0. When the master knows the pincode, it must
  belong to the chosen city ("This pincode is in Mumbai, not Pune."). Pincodes not in the master are
  accepted, so customers are not blocked before admin loads all ~19,000 pincodes.
  Set `PINCODE_STRICT=true` once the list is complete to also refuse unknown pincodes.
- **Invoices** now show the supplier's city, state, GST state code (place of supply) and pincode.
- Supplier and request CSV exports have state and pincode columns. Reports show the city name.

## 5. Site-wide location filter (state -> city)
The website / app keeps the user's chosen state and city and sends `state_id` / `city_id`
in the body of every list call. Both optional; `city_id` is the narrower one; a city that is not
in the given state is a 400 (`errors.city_id`). Same rule everywhere:

| API | Filter applies to |
|---|---|
| `POST browse/categories/` (new POST; GET still = all India) | `listing_count` per category |
| `POST browse/listings/search/` | listings serving that city / any city in that state (counted once) |
| `POST browse/listings/detail/` | new `similar` list: up to 6 live listings in the same category from that place |
| `POST customer/requests/search/` | my requests |
| `POST supplier/leads/search/` | my leads |
| `POST admin/requests/search/`, `admin/listings/search/`, `admin/suppliers/search/` | admin lists (supplier search: old `city` text filter replaced by `state_id` / `city_id`) |

`browse/reviews/search/` is per listing or supplier, so it needs no location filter.

## 6. Breaking changes for the frontends (apps are not live yet)
- Profile forms send `city_id` (dropdown) instead of city text; suppliers also send `pincode`.
- Admin city create / update sends `state_id` instead of the state text.
- Event request forms add the address fields; submit needs `venue_pincode`.
- Admin supplier search: `city` text filter -> `state_id` / `city_id`.
- The tests of batches 1 to 6 were updated to these shapes.

ui_instructions updated: `events` (admin, customer, supplier), `accounts` (admin, customer, supplier),
`event_requests` (admin, customer, supplier), `listings` (admin, customer).

## 7. Files
New: `events/india_states.py`, `events/locations.py`, `scripts/test_batch_7.py`, 3 migrations, this file.
Changed: `events` (models, serializers, views, urls, seed_catalog), `accounts`, `event_requests`,
`listings`, `payments/services.py`, `adminpanel/exports.py`, `adminpanel/reports.py`,
`config/settings.py`, old test scripts, README (section 11), `.env.example`.

**Delete these 4 empty stub files** (they were unused and a zip cannot delete files):
```
accounts/admin.py
accounts/tests.py
events/admin.py
events/tests.py
```
PowerShell: `Remove-Item accounts\admin.py, accounts\tests.py, events\admin.py, events\tests.py`

## 8. Run
```powershell
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_catalog      # adds the 36 states (safe to re-run)
python scripts/test_all.py
```
New env values (optional): `PINCODE_STRICT=false`, `THROTTLE_UPLOADS=20/minute`.
