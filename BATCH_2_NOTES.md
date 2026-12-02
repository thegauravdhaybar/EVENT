# Batch 2 of 5: subscriptions, listings, admin listing approval, customer browse

Same rules as batch 1: Serializer + APIView, #A/#S/#C marks, no ids in URLs,
FileField + common/storage/s3.py for files, works without Redis.

## New apps
- `subscriptions`: SubscriptionPlan, SupplierSubscription.
  Supplier: plans, my plan (days left, listings used/limit), history.
  Admin: plan create/detail/update/delete, subscription search, manual activate
  (offline payment), extend, cancel.
  Commands: `python manage.py seed_plans`, `python manage.py expire_subscriptions` (daily).
- `listings`: Listing, ListingMedia (photos JPG/PNG/WEBP, videos MP4).
  Supplier: search/create/detail/update/delete, submit/pause/resume,
  media upload/delete/set-cover/reorder.
  Admin: approval queue, detail, approve, reject.
  Customer (public, no login needed): category tiles with counts, search with
  filters and sort, listing detail without supplier phone/email.

## Rules built in
- Publishing needs: approved supplier, a running plan, a free place in the plan
  (APPROVED + PENDING_APPROVAL listings count), at least one photo.
- Customers see a listing only while: listing APPROVED, supplier APPROVED and active,
  category active, subscription running. When a plan ends, listings hide automatically.
- Renewal adds the new period after the current one ends.
- Editing a live listing sends it back to DRAFT for a new admin check.
- Files saved as `listings/listing<id>/image_<random>.jpg` (path only in MySQL),
  APIs return `file` + temporary `file_url`.

## Settings / .env
New variables (already in .env.example; add them to your .env if you want to change them):
`CORS_ALLOW_ALL_ORIGINS`, `LISTING_IMAGE_MAX_MB`, `LISTING_VIDEO_MAX_MB`,
`LISTING_MAX_IMAGES`, `LISTING_MAX_VIDEOS`. Defaults work without adding them.

## Tests
`scripts/test_batch_2.py`: 48 tests. `scripts/test_batch_1.py` still passes (76).
