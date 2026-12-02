# Batch 3 of 5: event requests, leads, connect

Same rules as before: Serializer + APIView, #A/#S/#C marks, no ids in URLs,
works without Redis.

## New app: `event_requests`
Models: EventRequest, EventRequestItem (one service in the package),
RequestStatusHistory (timeline), RequestNote (internal admin notes),
Lead (admin -> supplier for one item), Connection (customer <-> supplier contact shared).

- Customer (#C): build a request as a DRAFT (details + services, optional preferred
  listing from browse, estimated total), submit, cancel with reason, confirm after
  being connected, timeline. `customer/requests/...`
- Admin (#A): inbox with filters + counts per status, full detail, assign to an admin,
  internal notes, status changes (checked moves), reschedule, supplier suggestions per
  item, send leads, connect. `admin/requests/...`
- Supplier (#S): leads inbox, detail (opening marks VIEWED), accept, quote, decline,
  mark job done. `supplier/leads/...`

## Rules built in
- Status moves: DRAFT -> SUBMITTED -> UNDER_REVIEW -> SUPPLIERS_CONTACTED -> CONFIRMED -> COMPLETED,
  CANCELLED from any open status. Wrong moves give 400. Every move is in the timeline.
- After submit the customer cannot edit; admin can reschedule with a note.
- Suggestions = live listings in the same category serving the request's city, cheapest first.
- One lead per supplier per item (DB constraint). Sending again skips, does not fail.
- Leads expire after `LEAD_EXPIRY_HOURS` (48). Accept/quote need a running subscription.
- Contacts are private until admin connects: then the customer sees the supplier's phone/email
  and the supplier sees the customer's. Before that, neither side sees the other.
- Cancelling a request cancels unanswered leads.
- Audit log: request.assign / status / update / send_leads / connect.

## Commands
`python manage.py expire_leads` (run hourly). Celery beat runs it when Redis is set (see BATCH_4_NOTES.md).

## Settings / .env
New: `LEAD_EXPIRY_HOURS=48` (already in .env.example, default works without adding it).

## Tests
`scripts/test_batch_3.py`: 43 tests. Batches 1 (76) and 2 (48) still pass.
