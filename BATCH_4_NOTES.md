# Batch 4 of 5: payments, notifications, background jobs

Same rules as before: Serializer + APIView, #A/#S/#C marks, no ids in URLs,
works without Redis.

## New apps
- `payments` (Razorpay). PaymentOrder, WebhookEvent.
  - #S `supplier/payments/create-order/`: the amount comes from the plan on the server.
  - #S `supplier/payments/verify/`: checks the checkout signature (HMAC with the key secret).
  - `payments/razorpay/webhook/`: Razorpay calls it. Checks `X-Razorpay-Signature` with the
    webhook secret. Each event id is handled once (WebhookEvent is unique).
  - The plan is activated exactly once. Whichever of verify and webhook comes first wins,
    because the order row is locked with `select_for_update`.
  - Webhook amount mismatch means no activation. Renewal starts when the current plan ends.
  - Invoice number `INV-YYYYMM-000123`. Invoice JSON for the supplier and the admin.
  - #S `supplier/payments/search/` and `invoice/`. #A `admin/payments/search/` and `detail/`.
  - All Razorpay code is in `payments/razorpay.py` and uses only the Python standard library.
- `notifications`: Notification (the in-app bell) and DeviceToken (Firebase push).
  - Each role has its own URLs: `customer/notifications/...`, `supplier/notifications/...`
    and `admin/notifications/...` with `search`, `unread-count`, `mark-read`,
    `devices/register` and `devices/unregister`.
  - #A `admin/notifications/broadcast/` sends an announcement to ALL, SUPPLIER or CUSTOMER users.
  - `notify()` saves the in-app notification and then sends email and push in the background.
  - Push stays off until `FCM_CREDENTIALS_FILE` is set and `pip install firebase-admin` is done.
- Notifications are now sent by earlier flows:
  - Supplier approve, reject and block.
  - Listing approve and reject.
  - Manual plan activation.
  - Request submitted (to admins), status changes (to the customer), new lead (to the supplier),
    lead answered (to the assigned admin, or all admins if nobody is assigned), connected (to both).
  - Payment success, plan reminders at 7, 3 and 1 days, and plan expired.

## Background jobs: with or without Redis
`config/celery.py` is the Celery app.

**Without Redis (`REDIS_URL` empty, default):** nothing extra to run. Emails and push
are sent inside the request. Schedule these commands with Windows Task Scheduler or cron:

| Command | When |
|---|---|
| `python manage.py expire_leads` | every hour |
| `python manage.py expire_subscriptions` | daily 00:10 |
| `python manage.py send_subscription_reminders` | daily 09:00 |
| `python manage.py expire_payment_orders` | daily 01:00 |

Each command is safe to run more than once. Reminders are recorded, so a supplier
gets each one only once.

**With Redis (`REDIS_URL=redis://127.0.0.1:6379/0`):** run two extra processes and
skip the scheduled commands:
```
celery -A config worker -l info --pool=solo     (Windows needs --pool=solo; Linux can drop it)
celery -A config beat -l info
```
Batch 5 adds these to Docker.

## Razorpay setup (test mode)
1. In the Razorpay dashboard, switch to Test Mode. Go to API Keys, generate a key, and put
   `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` in `.env`.
2. Go to Webhooks and add a webhook:
   - URL `https://<public-url>/api/v1/payments/razorpay/webhook/`
   - Events `payment.captured`, `payment.failed`, `order.paid`
   - Any secret, which also goes in `RAZORPAY_WEBHOOK_SECRET`.
   On your laptop, expose port 8000 with a tunnel (ngrok / cloudflared) to test webhooks.
   Verify alone works without the webhook.
3. Pay with Razorpay's test cards or UPI `success@razorpay`.

## Settings / .env (all in .env.example)
- New variables: `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`,
  `PAYMENT_ORDER_EXPIRY_HOURS`, `INVOICE_COMPANY_NAME`, `INVOICE_COMPANY_ADDRESS`,
  `INVOICE_GSTIN`, `NOTIFICATION_EMAILS`, `FCM_CREDENTIALS_FILE`, `SUBSCRIPTION_REMINDER_DAYS`
  and `THROTTLE_PAYMENTS`. `REDIS_URL` is now explained.
- New packages in requirements.txt: `celery` and `redis` (plus their dependencies). Run
  `pip install -r requirements.txt`.

## Tests
`scripts/test_batch_4.py` has 37 tests. Razorpay is faked, so no keys or internet are needed.
Batches 1, 2 and 3 still pass.
