# Batch 12: Customer-Driven Sequential Supplier Selection Workflow

## Overview
Replaced the manual admin-mediated lead dispatch and connection flow with a **customer-driven, sequential supplier selection** workflow while preserving full admin visibility and optional manual intervention.

## Key Changes

### 1. Models & Migrations (`event_requests/models.py`, `0006`, `0007`)
- `EventRequest`: Added `sequential_acknowledged` and `sequential_acknowledged_at`.
- `EventRequestItem`: Added `selection_status` (`PENDING`, `SEARCHING`, `WAITING_CUSTOMER`, `CONFIRMED`, `EXHAUSTED`, `CANCELLED`), `current_preference_priority`, and `confirmed_lead`.
- `EventRequestItemSupplierPreference`: Ordered preference list (`request_item`, `listing`, `priority`, `status`) with unique constraints on `(request_item, listing)` and `(request_item, priority)`.
- `Lead`: Added `customer_decision_status` (`NONE`, `PENDING`, `ACCEPTED`, `REJECTED`, `EXPIRED`), `customer_decision_deadline`, `customer_decided_at`, and `customer_rejection_reason`.
- Data migration `0007` migrates existing `preferred_listing` values to priority `1`.

### 2. Business Logic (`event_requests/services.py`, `tasks.py`, `config/settings.py`)
- `set_item_preferences()`: Validates eligible listings (`visible_listings()`, matching category & city, excluding customer's own listings) and saves ordered preferences.
- `submit_request()`: Requires `acknowledge_sequential=True`, transitions to `SUPPLIERS_CONTACTED`, and dispatches a lead only to the first-preference supplier per item.
- `send_next_preferred_supplier()`: Uses `transaction.atomic()` + `select_for_update()` to contact the next `PENDING` supplier or mark the item `EXHAUSTED`.
- `answer_lead()`: `DECLINED` advances to the next supplier; `ACCEPTED`/`QUOTED` moves the item to `WAITING_CUSTOMER` with `customer_decision_deadline` (`CUSTOMER_DECISION_EXPIRY_HOURS`, default 48h).
- `customer_decide_lead()`: `ACCEPT` creates `Connection`, confirms the item, and confirms `EventRequest` only when all items are `CONFIRMED`. `REJECT` advances to the next supplier.
- `expire_old_leads()` & `expire_customer_decisions()`: Idempotent expiry handlers wired into `expire_leads_task`.

### 3. APIs & UI Instructions
- `POST /api/v1/customer/requests/items/add/` & `items/update/`: Accept `preferred_listing_ids` (ordered array).
- `POST /api/v1/customer/requests/submit/`: Requires `acknowledge_sequential: true`.
- `POST /api/v1/customer/requests/lead-decision/`: Customer `ACCEPT` / `REJECT` endpoint.
- Updated `event_requests/ui_instructions/customer.txt`, `supplier.txt`, and `admin.txt`.

### 4. Tests (`event_requests/tests.py`)
- Added `SequentialSupplierWorkflowTests` (7 tests covering submission acknowledgement, sequential dispatch, supplier decline/accept/quote, customer accept/reject/auth, idempotent expiry, exhaustion, independent item confirmation, and cancellation).
