# Batch 1 of 5: foundation, accounts, catalog, supplier approval

## Rules used in every batch
- APIs are plain `serializers.Serializer` + `APIView`, marked `#A` (admin), `#S` (supplier), `#C` (customer).
- GET for simple lists. POST for lists with filters (`.../search/`).
- **No ids in URLs.** APIs that work on one record take `{"id": 12}` in the JSON body
  (`.../detail/`, `.../update/`, `.../delete/`, `.../approve/` ...).
- No Django admin website. The admin panel is your own frontend on the #A APIs.
  Admin accounts: `python manage.py createsuperuser`.
- Files: models use `models.FileField(upload_to=...)`. MySQL stores only the path
  (e.g. `profile/user12.jpg`). APIs return the path and a temporary link
  (`photo` + `photo_url`, `file` + `file_url`). The link is never saved.
- Storage: `common/storage/s3.py` is a Django storage backend. With `AWS_S3_BUCKET`
  set, files go to the private S3 bucket; with it empty they go to the local `media/` folder.
  To change provider later, change only that file (or `STORAGES` in settings).
- `common/` holds only `storage/s3.py`, `permissions.py` and `exceptions.py`.
  Everything else lives inside the app that uses it.

## What is in this batch
- `config/settings.py` driven by `.env` (see `.env.example`): rate limits, JWT rotation
  and blacklist, CORS, security headers when DEBUG is off, Asia/Kolkata time zone, logging,
  storage, OTP and upload limits. `config/views.py` has the health check.
- `accounts`: register, login, refresh, logout, me, profile photo, change password,
  OTP verify, forgot/reset password, customer profile, supplier profile, supplier KYC files,
  admin supplier approve/reject/block, admin user search/detail/block/unblock.
- `events` (catalog): Category, EventType, City with public lists, admin
  list/create/detail/update/delete and `python manage.py seed_catalog`.
- `adminpanel` (new app): AuditLog for every admin action and the audit log search API.
- `ui_instructions/` in each app: `admin.txt`, `supplier.txt`, `customer.txt`.
- `scripts/test_batch_1.py`: 76 tests.

## URL changes from your current code
| Old | New |
|---|---|
| /api/auth/login/ | /api/v1/auth/login/ |
| /api/auth/refresh/ | /api/v1/auth/token/refresh/ |
| /api/auth/me/ | /api/v1/auth/me/ |
| /api/auth/register/customer/ | /api/v1/auth/register/customer/ |
| /api/auth/register/supplier/ | /api/v1/auth/register/supplier/ |
| /api/auth/supplier/profile/ | /api/v1/supplier/profile/ |
| /api/events/types/ | /api/v1/catalog/event-types/ |
| /admin/ (Django admin site) | removed |

Errors always look like `{"message": "...", "errors": {...}}`.

## Files to delete from your checkout (a zip cannot delete files)
- accounts/admin.py
- events/admin.py
- accounts/tests.py, events/tests.py (empty; tests live in scripts/)

If you already unzipped the first batch 1 zip, also delete:
- common/models.py, common/pagination.py, common/files.py, common/views.py
- adminpanel/admin.py
Its migrations are kept as they are; the new `accounts/migrations/0004_batch1_file_fields.py`
continues from them, so `migrate` works whether you ran the first zip or not.
