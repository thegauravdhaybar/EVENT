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

Stack: Python 3.13, Django 6.1, Django REST Framework, SimpleJWT, MySQL 8, optional Redis + Celery,
S3 (or a local folder) for files, Razorpay for payments.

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
python manage.py seed_catalog         # starter categories, event types, cities
python manage.py seed_plans           # starter supplier plans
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
python scripts/test_batch_5.py        # or one batch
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

## 3. Project layout

```
config/          settings (all from .env), urls, celery app, Swagger schema, health check
common/          only: storage/s3.py (file storage), permissions.py (roles), exceptions.py (error format)
accounts/        users, login (JWT), OTP, profiles, profile photo, supplier KYC, admin user/supplier review
events/          catalog: categories, event types, cities
subscriptions/   plans, supplier subscriptions, reminders, expiry
listings/        supplier listings, photos/videos, admin approval, public browse
event_requests/  customer requests, admin inbox, leads, connections
payments/        Razorpay orders, verify, webhook, invoices (all Razorpay code in payments/razorpay.py)
notifications/   in-app bell, email, Firebase push, broadcast
adminpanel/      audit log, dashboard, reports, CSV exports
scripts/         test_batch_1..5.py, test_all.py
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
- Errors always look like `{"message": "text to show", "errors": {"field": ["..."]}}`.
- Status codes: 400 wrong input, 401 not logged in or token expired (refresh it), 403 wrong role,
  404 not found or not yours, 409 not allowed in the current status, 429 too many requests.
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

## 7. Background jobs (Redis is optional)

| Job | Command (no Redis) | Celery beat (with Redis) |
|---|---|---|
| Expire unanswered leads | `python manage.py expire_leads` hourly | hourly |
| Expire finished plans + notify | `python manage.py expire_subscriptions` daily | 00:10 |
| Plan ending reminders (7/3/1 days) | `python manage.py send_subscription_reminders` daily | 09:00 |
| Expire unpaid payment orders | `python manage.py expire_payment_orders` daily | 01:00 |

- **Without Redis** (`REDIS_URL` empty): emails and push are sent inside the request.
  Put the commands above in Windows Task Scheduler or cron. They are safe to run more than once.
- **With Redis**: set `REDIS_URL`, then run `celery -A config worker -l info` (add `--pool=solo` on Windows)
  and `celery -A config beat -l info`. Rate limits are then shared across servers too.

## 8. Deploy with Docker (one Linux server)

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
`beat` and `nginx` on port 80.

- **HTTPS:** put the server behind a load balancer or Cloudflare that handles TLS, or add certbot to nginx.
  While you only have plain http, set `DJANGO_SECURE_SSL_REDIRECT=false`.
- **Files:** use S3 in production. nginx does **not** serve `/media/`, so KYC documents stay private.
- **Logs:** `docker compose logs -f web worker`
- **Updates:** `git pull && docker compose up -d --build`. Migrations run automatically.

## 9. Production checklist

- [ ] `DJANGO_DEBUG=false`, strong `DJANGO_SECRET_KEY`, real `DJANGO_ALLOWED_HOSTS`
- [ ] `CORS_ALLOW_ALL_ORIGINS=false` and `CORS_ALLOWED_ORIGINS` set to your web apps
- [ ] HTTPS in front, `DJANGO_NUM_PROXIES` = number of proxies (1 behind nginx)
- [ ] `EMAIL_MODE=smtp` with real SMTP settings
- [ ] Private S3 bucket (Block Public Access on), IAM user limited to that bucket
- [ ] Razorpay **live** keys and webhook secret, and the webhook URL added in the dashboard
- [ ] `API_DOCS_ENABLED=false` (or protect `/api/docs/`)
- [ ] Redis + worker + beat running, or the 4 commands scheduled
- [ ] Database backups (e.g. a daily `mysqldump`, or managed RDS snapshots)
- [ ] `python manage.py check --deploy` shows no issues
