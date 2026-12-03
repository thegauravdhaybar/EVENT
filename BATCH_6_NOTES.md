# Batch 6: no-worker reliability, Firebase, reviews, help tickets, dashboards

Same rules as before: Serializer + APIView, #A/#S/#C marks, no ids in URLs, everything
under `/api/v1/`, one S3 service, slim `common/`. Nothing that already existed was
duplicated: admin reports and the dashboard were extended in `adminpanel`, and the
notification app from batch 4 was extended.

**29 new APIs** (+ existing ones extended, listed below).

## 1. Works without Redis, Celery or any worker
A worker can crash or never be started. The app now stays correct either way.
- **Email and push** are sent straight after the change is saved (no `.delay()` any more).
  A failed send never breaks the API. The row remembers it (`email_wanted` / `push_wanted`
  without `*_sent_at`) and it is retried up to 3 times within 2 days.
- **Statuses are right when read:** request lists close past-date requests, the supplier's
  plan / history expire ended plans, payment lists expire old orders, lead lists expire old leads.
- **Housekeeping** (`config/housekeeping.py`): lead expiry, plan expiry + reminders, payment
  order expiry, closing past requests, closing resolved tickets, retrying email / push.
  - Runs by itself on normal API traffic, at most once every `HOUSEKEEPING_MINUTES` (default 10).
  - Runs for one user when they open the app (bell `unread-count` / `search`, supplier dashboard),
    so a supplier's "plan ends in 3 days" reminder appears even if no job ever ran.
  - Optional: `python manage.py run_housekeeping` from cron / Task Scheduler.
  - Every job is safe to repeat and to run in two processes at once (conditional updates,
    unique reminder rows), and handles a limited number of rows per run.
- Celery, Redis, the worker and beat are now optional extras (README section 8).

## 2. Firebase push (Android, iOS, web) and notifications
- `firebase-admin` is in requirements.txt. Push goes to Android, iOS (APNs sound) and web
  (webpush), 500 devices per Firebase call. Invalid tokens are switched off automatically.
- Admins now get push too (web), for new requests, lead answers and tickets.
- Broadcast push goes out in one go (grouped tokens), not one call per user.
- README section 7: step-by-step Firebase console setup (Android, iOS APNs key, web VAPID key,
  service account key, `.env`, Docker mount `./secrets`).
- New: `POST {customer|supplier|admin}/notifications/delete/` with `{"ids": [..]}` or `{"all": true}`.
  (List, unread count, mark read / mark all read, device register / unregister already existed.)

## 3. Requests close by themselves after the event date
Nobody has to tap "done". The day after `event_date`:
- a request with a connected supplier → **COMPLETED**, and the customer gets one
  `review.request` notification
- a request with no connected supplier → **CANCELLED** ("Event date passed.")
- Supplier `mark-done` stays, but is optional. Admin can still complete by hand (also asks for a review).

## 4. New app `reviews`: rating + delivery check (7 APIs)
| Role | Method + URL | Purpose |
|---|---|---|
| #C | POST `customer/reviews/create/` | stars 1-5, comment, "delivered?" yes/no. **No opens a HIGH DELIVERY ticket** |
| #C | POST `customer/reviews/search/` | suppliers still to rate + my reviews |
| #S | POST `supplier/reviews/search/` | my reviews + average + stars |
| #S | POST `supplier/reviews/reply/` | public reply |
| #A | POST `admin/reviews/search/` | all reviews, filters (bad ones, not delivered, hidden) |
| #A | POST `admin/reviews/hide/` | hide / show (audit-logged) |
| public | POST `browse/reviews/search/` | reviews of a listing's supplier |

One review per connection, only after COMPLETED, within `REVIEW_WINDOW_DAYS` (60).
Public listings (search + detail) now show `rating_average` and `rating_count`.

## 5. New app `support`: help tickets (15 APIs)
| Role | URLs | Purpose |
|---|---|---|
| #C and #S | `{customer,supplier}/support/tickets/create/ search/ detail/ reply/ close/` (10) | open a ticket (optional file + linked request), chat, close |
| #A | `admin/support/tickets/search/ detail/ reply/ assign/ change-status/` (5) | inbox with filters, answer, assign + priority, status |

- Status: OPEN → IN_PROGRESS → WAITING_FOR_USER → RESOLVED → CLOSED. A user reply reopens it.
  RESOLVED with no reply for `SUPPORT_AUTO_CLOSE_DAYS` (7) closes by itself.
- Attachments: PDF / JPG / PNG / WEBP, checked by their real bytes, max `SUPPORT_ATTACHMENT_MAX_MB`,
  stored through `common/storage/s3.py` (S3 or local) as `support/...`.
- Notifications both ways (push + in-app; email to users). Rate limit `THROTTLE_SUPPORT` (20/hour).

## 6. Admin (in `adminpanel`, 3 new APIs + dashboard extended)
- `GET admin/dashboard/` now also has `trends` (12 months: new customers, new suppliers,
  requests, connections, revenue) for graphs, `support` and `reviews` blocks, and
  `to_do.tickets_to_answer`.
- New `POST admin/reports/reviews/` and `POST admin/reports/support/`. With both dates they also
  return the previous period of the same length and the % change.
- New `GET admin/reports/list/`: the report options (title, URL, filters, CSV export) for the
  Reports page.

## 7. Supplier dashboard (1 API, in `event_requests`)
`GET supplier/dashboard/`: plan + days left, cards (new leads, leads / won this month, answer
rate, response time, upcoming and completed jobs, rating, live listings, open tickets),
next 5 events, 6-month graph, numbers per listing. Customers get no dashboard (their request
list already covers it).

## Migrations
`notifications 0002`, `event_requests 0002`, `reviews 0001`, `support 0001`. Run `python manage.py migrate`.

## Settings / .env (all in .env.example)
New: `HOUSEKEEPING_MINUTES`, `REVIEW_WINDOW_DAYS`, `SUPPORT_ATTACHMENT_MAX_MB`,
`SUPPORT_AUTO_CLOSE_DAYS`, `THROTTLE_SUPPORT`. `FCM_CREDENTIALS_FILE` and `REDIS_URL` are
explained again. New packages: `firebase-admin` (+ its dependencies): run `pip install -r requirements.txt`.

## Frontend
Updated `ui_instructions`: adminpanel (dashboard, reports page), event_requests (supplier
dashboard, auto-complete), listings (stars), notifications (delete, new kinds, admin web push),
and new reviews/ and support/ files for all 3 roles.

## Tests
`scripts/test_batch_6.py` has 45 tests. `scripts/test_all.py` now runs batches 1 to 6.
Batches 1 to 5 still pass unchanged.
