# EVENT backend

Django REST API for an event marketplace with three apps on top of it:

| Who | App | Marked in code |
|---|---|---|
| Admin | Admin panel (web) | `#A` |
| Supplier | Supplier app (photographers, caterers, bands ...) | `#S` |
| Customer | Customer app (people planning an event) | `#C` |

**How it works:**
- Suppliers sign up and upload KYC. Admin approves them.
- Suppliers buy a plan (Razorpay) and publish listings, which admin approves.
- Customers browse the listings and send an event request with the services they need.
- Admin sends leads to matching suppliers. Suppliers accept, quote or decline.
- Admin connects the customer and the supplier. Only then can each see the other's phone and email.
- The day after the event date the request completes by itself (nobody has to tap "done").
  The customer is asked once to rate the supplier and say if the service was delivered.
  "Not delivered" opens a help ticket for admin at once.
- Customers and suppliers can open help tickets; admin answers them in the admin panel.

Stack: Python 3.13, Django 6.1, Django REST Framework, SimpleJWT, MySQL 8, S3 (or a local folder)
for files, Razorpay for payments, Firebase (FCM) for push. Redis + Celery are optional: nothing
depends on a worker (see section 8).

---

## 1. Run it on your laptop (Windows, PowerShell)

```powershell
# once
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # then open .env and fill DB_*, DJANGO_SECRET_KEY
```

Create the database in MySQL 8 (MySQL Workbench or the `mysql` command line):

```sql
CREATE DATABASE event_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'event_user'@'localhost' IDENTIFIED BY 'your-password';
GRANT ALL PRIVILEGES ON event_db.* TO 'event_user'@'localhost';
-- the tests create test_event_db, so also:
GRANT ALL PRIVILEGES ON test_event_db.* TO 'event_user'@'localhost';
```

```powershell
python manage.py migrate
python manage.py createsuperuser      # your admin login for the admin panel
python manage.py seed_catalog         # starter categories, event types, all 36 states, a few cities
python manage.py seed_plans           # starter supplier plans
python manage.py seed_demo            # optional: demo logins + data (password Demo@12345), see section 12
python manage.py runserver
```

- Health: http://127.0.0.1:8000/api/v1/health/
- Swagger: http://127.0.0.1:8000/api/docs/ (on while `DJANGO_DEBUG=true`). To use it, log in
  with `POST /api/v1/auth/login/`, press **Authorize** and paste the `access` token.

No Redis, S3, Razorpay or Firebase account is needed to start. Each one switches on when its
`.env` values are filled in.

## 2. Tests

```powershell
python scripts/test_all.py            # every batch, one summary
python scripts/test_batch_9.py        # or one batch
```

Each script creates its own `test_<DB_NAME>` database and deletes it at the end. Your data is not touched.
Razorpay and S3 are faked in tests, so no keys or internet are needed.

| Script | Covers |
|---|---|
| test_batch_1.py | auth, JWT, OTP, profiles, photo, KYC, supplier approval, catalog, audit log |
| test_batch_2.py | plans, subscriptions, listings + media, listing approval, browse |
| test_batch_3.py | event requests, matching, leads, connect, confirm, job done |
| test_batch_4.py | Razorpay order/verify/webhook, invoices, notifications, reminders, Celery |
| test_batch_5.py | dashboard, reports, CSV, Swagger, security checks, one full end-to-end flow |
| test_batch_6.py | no-worker delivery + housekeeping, notification delete, auto-complete, reviews, support tickets, new reports, supplier dashboard |
| test_batch_9.py | sign-up with email OTP first (send, verify, register), token rules, forgot password |
| test_batch_10.py | one sign-up, apply as supplier, supplier on the customer side, no leads on own request, locations app |
| test_batch_8.py | load_pincodes (India Post directory), seed_demo (demo logins + data, clear, refuses on live) |
| test_batch_7.py | location master: states, cities, pincodes, bulk insert + CSV upload + sample, venue address, profile city + pincode, site-wide state/city filter |
| test_batch_11.py | venue type master (admin CRUD, public list), optional venue type on event requests, supplier lead, CSV export |

## 3. Project layout

```
config/          settings (all from .env), urls, housekeeping (time-based jobs without a worker),
                 optional celery app, Swagger schema, health check
common/          storage/s3.py (file storage), permissions.py (roles), exceptions.py (error format),
                 admin_crud.py (shared admin list/create/detail/update/delete views for master data)
accounts/        users, login (JWT), OTP, profiles, profile photo, supplier KYC, admin user/supplier review
events/          catalog: categories, event types, venue types
locations/       location master (states -> cities -> pincodes), bulk / CSV import, India Post pincode loader
subscriptions/   plans, supplier subscriptions, reminders, expiry
listings/        supplier listings, photos/videos, admin approval, public browse
event_requests/  customer requests, admin inbox, leads, connections, auto-complete, supplier dashboard
payments/        Razorpay orders, verify, webhook, invoices (all Razorpay code in payments/razorpay.py)
notifications/   in-app bell, email, Firebase push (Android, iOS, web), broadcast, delete
reviews/         customer ratings + "was it delivered?" check, supplier replies, admin hide
support/         help tickets for customers and suppliers, admin inbox
adminpanel/      audit log, admin dashboard (+ graphs), ALL admin reports, reports list, CSV exports
scripts/         test_batch_1..9.py, test_all.py
docker/          gunicorn, nginx, entrypoint      (+ Dockerfile, docker-compose.yml at the root)
```

Every app has `ui_instructions/admin.txt`, `supplier.txt` and `customer.txt`. They give the
screens, the API calls in order, the request bodies and the response fields for each frontend.
The `BATCH_N_NOTES.md` files explain what each delivery added.

## 4. API rules (all apps)

- Everything is under `/api/v1/`. Send `Authorization: Bearer <access token>`.
- **No ids in URLs.** Work on one record with `POST .../detail/`, `.../update/`, `.../delete/` and
  `{"id": 12}` in the body.
- Simple lists use `GET`. Lists with filters use `POST .../search/` with
  `{"page", "page_size", ...filters}` and return `{"count", "page", "page_size", "total_pages", "results"}`.
- Each role has its own URLs: `admin/...`, `supplier/...` and `customer/...`. Using another role's URL gives 403.
  Exception: a supplier is also a customer, so a SUPPLIER account may use every `customer/...` URL.
- Errors always look like `{"message": "text to show", "errors": {"field": ["..."]}}`.
- Status codes: 400 wrong input, 401 not logged in or token expired (refresh it), 403 wrong role,
  404 not found or not yours, 409 not allowed in the current status, 429 too many requests.
- Sign-up: `POST auth/register/otp/send/ {"email"}` → `POST auth/register/otp/verify/ {"email", "otp"}`
  (returns `otp_token`) → `POST auth/register/` with `otp_token`. The account starts verified and is a
  customer. `REGISTER_OTP_REQUIRED=false` in `.env` makes the token optional.
- Become a supplier: a logged-in customer sends `POST supplier/profile/` (business profile). The account is
  labeled SUPPLIER (approval PENDING), keeps all customer features, and gets new tokens in the answer.
- Forgot password: `POST auth/password/forgot/ {"email"}` (emails a code) → `POST auth/password/reset/ {"email", "otp", "new_password"}`.
- Login: `POST auth/login/` returns `access` (15 min) and `refresh` (7 days).
  `POST auth/token/refresh/` returns a new pair, and the old refresh token stops working.
  `POST auth/logout/` blacklists the refresh token.

## 5. Files (photos, videos, KYC)

Models use normal `FileField(upload_to=...)`. MySQL stores only the path, e.g. `profile/user12.jpg`.
APIs return the path and a temporary link (`photo` + `photo_url`, `file` + `file_url`). The link
expires after `AWS_S3_URL_EXPIRY_SECONDS` and is never stored.

- `AWS_S3_BUCKET` set: files go to a **private** S3 bucket (`common/storage/s3.py`).
- `AWS_S3_BUCKET` empty: files go to the local `media/` folder, served only while `DJANGO_DEBUG=true`.

To move to another provider later, replace `common/storage/s3.py` (or `STORAGES` in settings).
No model or view changes.

## 6. Payments (Razorpay)

1. `POST supplier/payments/create-order/ {"plan_id"}`. The price always comes from the plan on the server.
2. The app opens Razorpay Checkout and the supplier pays.
3. `POST supplier/payments/verify/` sends the 3 values that checkout returns. The signature is checked.
4. Razorpay also calls `payments/razorpay/webhook/` (signature checked, each event handled once).

Whichever of verify and the webhook arrives first activates the plan. The other changes nothing.
See `.env.example` for the keys and the webhook setup, and `payments/ui_instructions/` for the app flow.

## 7. Firebase push notifications (Android, iOS, web)

Every notification is saved in the database (the bell in each app). Push is an extra copy sent
to the user's phones / browsers through Firebase Cloud Messaging. Push is off until step 3 is done;
everything else works without it.

**1. Create the Firebase project** (once): https://console.firebase.google.com → Add project.

**2. Add your apps** in Project settings → General → Your apps:
- **Android**: package name of the app → download `google-services.json` into the Android app.
- **iOS**: bundle id → download `GoogleService-Info.plist` into the iOS app. Then
  Project settings → Cloud Messaging → Apple app configuration → upload your **APNs auth key**
  (.p8 from developer.apple.com → Keys). Without it iOS gets no push.
- **Web** (admin panel and any web app): register a web app → copy the `firebaseConfig` into the
  web app. Then Project settings → Cloud Messaging → Web Push certificates → **Generate key pair**:
  that is the VAPID key the web app passes to `getToken()`. The site needs HTTPS (localhost is fine)
  and a `firebase-messaging-sw.js` service worker at the site root.

**3. Give the server its key**
- Project settings → Service accounts → **Generate new private key** → a JSON file downloads.
- Keep it out of Git. Put it on the server, e.g. `secrets/firebase.json` in the project folder
  (`secrets/` is git-ignored), and set in `.env`:
  ```
  FCM_CREDENTIALS_FILE=C:\path\to\event\secrets\firebase.json     (Windows)
  FCM_CREDENTIALS_FILE=/app/secrets/firebase.json                    (Docker: ./secrets is mounted)
  ```
- `firebase-admin` is already in requirements.txt. Restart the server.

**4. In each app** (customer, supplier, admin panel):
- After login, and whenever Firebase gives a new token:
  `POST {role}/notifications/devices/register/ {"token", "platform": "ANDROID|IOS|WEB"}`
- On logout, before deleting the JWT: `POST {role}/notifications/devices/unregister/ {"token"}`
- When a push is tapped, open the screen from `data.kind` + the ids in `data`
  (lists are in `notifications/ui_instructions/*.txt`).

**5. Test it**: log in on a phone, then send `POST admin/notifications/broadcast/` from the admin panel.

What gets a push: supplier approval, listing approval, new lead, connection, payment, plan reminders /
expiry, request status, "please review", new review, help ticket replies, announcements; admins get
new requests, lead answers and new / answered tickets. Uninstalled apps are removed automatically.

## 8. Time-based work without any worker

Nothing depends on Redis, Celery, cron or a worker. If a worker crashes or is never started,
the app is still correct:

- **Email and push** are sent straight after the change is saved, in the same process.
  A failed send never breaks the API. It is retried up to 3 times within 2 days.
- **Rules are checked when data is read**: an expired lead cannot be answered, an ended plan does
  not count, a request whose event date has passed is closed the moment someone opens it.
- **Housekeeping** brings saved statuses up to date (`config/housekeeping.py`):

| Job | What it does |
|---|---|
| expire_leads | unanswered leads past their time → EXPIRED |
| expire_subscriptions | ended plans → EXPIRED + "plan ended" notification |
| subscription_reminders | "plan ends in 7 / 3 / 1 days", each once |
| expire_payment_orders | unpaid orders older than 24 h → EXPIRED |
| close_past_requests | day after the event: connected → COMPLETED (+ review request), else CANCELLED |
| close_resolved_tickets | RESOLVED tickets with no reply for 7 days → CLOSED |
| retry_notifications | failed / pending email and push |

  It runs by itself on normal API traffic, at most once every `HOUSEKEEPING_MINUTES` (default 10),
  and for one user when they open their app (bell / dashboard). Every job is safe to run again
  or in two processes at once, and handles a limited number of rows per run.

Optional extras (not needed):
- `python manage.py run_housekeeping` from Windows Task Scheduler / cron, e.g. every 15 minutes,
  if you want the jobs on a fixed clock even at night when nobody uses the app.
- The old commands (`expire_leads`, `expire_subscriptions`, `send_subscription_reminders`,
  `expire_payment_orders`) still work.
- With `REDIS_URL` set, Redis is used for the cache and shared rate limits. A Celery worker / beat
  can still run the old scheduled tasks, but nothing waits for them.

## 9. Deploy with Docker (one Linux server)

```bash
cp .env.example .env
# edit .env:
#   DJANGO_DEBUG=false
#   DJANGO_SECRET_KEY=<50+ random chars>   (the server refuses to start with a weak key)
#   DJANGO_ALLOWED_HOSTS=api.yourdomain.com
#   DB_PASSWORD=...  MYSQL_ROOT_PASSWORD=...
#   EMAIL_MODE=smtp + EMAIL_* , AWS_S3_* , RAZORPAY_*
#   CORS_ALLOWED_ORIGINS=https://admin.yourdomain.com   (and CORS_ALLOW_ALL_ORIGINS=false)
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py seed_catalog
docker compose exec web python manage.py seed_plans
curl http://localhost/api/v1/health/
```

`docker-compose.yml` runs MySQL 8.4, Redis, `web` (gunicorn, runs migrations on start), `worker`,
`beat` and `nginx` on port 80. `worker` and `beat` are optional and can be removed (section 8).
For push, put the Firebase key at `./secrets/firebase.json` (section 7).

- **HTTPS:** put the server behind a load balancer or Cloudflare that handles TLS, or add certbot to nginx.
  While you only have plain http, set `DJANGO_SECURE_SSL_REDIRECT=false`.
- **Files:** use S3 in production. nginx does **not** serve `/media/`, so KYC documents stay private.
- **Logs:** `docker compose logs -f web worker`
- **Updates:** `git pull && docker compose up -d --build`. Migrations run automatically.

## 10. Production checklist

- [ ] `DJANGO_DEBUG=false`, strong `DJANGO_SECRET_KEY`, real `DJANGO_ALLOWED_HOSTS`
- [ ] `CORS_ALLOW_ALL_ORIGINS=false` and `CORS_ALLOWED_ORIGINS` set to your web apps
- [ ] HTTPS in front, `DJANGO_NUM_PROXIES` = number of proxies (1 behind nginx)
- [ ] `EMAIL_MODE=smtp` with real SMTP settings
- [ ] Private S3 bucket (Block Public Access on), IAM user limited to that bucket
- [ ] Razorpay **live** keys and webhook secret, and the webhook URL added in the dashboard
- [ ] `API_DOCS_ENABLED=false` (or protect `/api/docs/`)
- [ ] Firebase key in `FCM_CREDENTIALS_FILE` (outside Git), APNs key uploaded for iOS, VAPID key in the web apps
- [ ] Optional: `python manage.py run_housekeeping` every 15 minutes (the app also runs it by itself)
- [ ] Database backups (e.g. a daily `mysqldump`, or managed RDS snapshots)
- [ ] `python manage.py check --deploy` shows no issues

## 11. Location master (states, cities, pincodes)

- `State` (name, code e.g. MH, GST code e.g. 27) -> `City` -> `Pincode` (6 digits + area name), all in the
  `locations` app (moved from `events` in batch 10; the tables are still named `events_state`, `events_city`,
  `events_pincode`). Rules and bulk import code: `locations/services.py`.
- `python manage.py seed_catalog` adds all 36 states / UTs with GST codes (safe to re-run).
- Load cities and pincodes from the admin panel: download the sample CSV
  (`GET admin/catalog/<states|cities|pincodes>/csv-sample/`), fill it, upload it
  (`POST .../csv-upload/`, or JSON rows to `.../bulk-insert/`). Rows are added or updated; any error
  means nothing is saved and every bad row is listed. `dry_run=true` only checks. Up to 25,000 rows per file.
  Order: states, then cities, then pincodes.
- Dropdowns for apps and the website (no login): `GET catalog/states/`, `POST catalog/cities/search/ {"state_id"}`,
  `POST catalog/pincodes/lookup/ {"pincode"}`.
- **Site-wide location filter:** browse and list APIs accept `state_id` and `city_id` in the body
  (browse categories / listing search / listing detail "similar", customer requests, supplier leads,
  admin requests / listings / suppliers). A city outside the given state is a 400.
- Event requests have `venue` (place name), `venue_address`, `landmark` and `venue_pincode` (required to submit).
  Since batch 11 they also have an optional `venue_type` from the admin-managed venue type master
  (`admin/catalog/venue-types/...`, public list `catalog/venue-types/`). Nothing is seeded for venue types.
  Customer and supplier profiles have `city_id` (from the master) and `pincode` (required for suppliers).
- Pincode check: always 6 digits; when the master knows the pincode it must belong to the chosen city.
  `PINCODE_STRICT=true` also refuses pincodes that are not in the master (switch on once the full list is loaded).
- **Full India list:** `python manage.py load_pincodes` loads every state, every district (as a city)
  and every pincode from the official India Post "All India Pincode Directory" (data.gov.in):
  - `--file <csv>`: the CSV downloaded from data.gov.in (free sign-up), or
  - `--fetch`: downloads it with your free data.gov.in API key (`DATA_GOV_IN_API_KEY` in `.env`);
    `--save pincodes.csv` keeps a copy. Add `--dry-run` to only count.
  Safe to re-run: only missing rows are added; your edits and existing cities (e.g. "Pune") are kept.

## 12. Demo data (local testing only)

```powershell
python manage.py seed_demo            # add (once; running again adds nothing)
python manage.py seed_demo --reset    # remove and add again with fresh dates
python manage.py seed_demo --clear    # remove all demo data
```
Password for every demo login: `Demo@12345`. Logins: `admin@demo.com`, `supplier1@demo.com` ...
`supplier5@demo.com`, `customer1@demo.com` ... `customer5@demo.com`. It adds approved suppliers with
plans and live listings (supplier5 waits for approval), requests in every status, leads, connections,
a review and help tickets. No files or images. Existing users and data are never touched; new rows
take the next free ids. It refuses to run when `DJANGO_DEBUG=false`.
