# Batch 8: full India pincode list + demo data

No new APIs and no migrations. Two new management commands, tests and docs.

## 1. `load_pincodes`: every state, district and pincode of India
Source: the official India Post **All India Pincode Directory** on data.gov.in (open government data).
Each row of that file is one post office: `pincode, officename, district, statename, ...`.

What gets stored (our location master from batch 7):
| Directory | Our table |
|---|---|
| statename | `State`, matched to the 36 states / UTs (old spellings like ORISSA, CHATTISGARH, PONDICHERRY, "DADRA & NAGAR HAVELI" are understood) |
| district | `City`. **One city per district**, so "city" in the dropdowns is the district (Pune, Mumbai, Thane...). An existing city with the same name in that state is reused, so the `seed_catalog` cities and anything linked to them stay. |
| pincode + officename | `Pincode` with `area_name` = office name without "B.O / S.O / H.O" (e.g. "Baner S.O" -> "Baner") |

Two ways to run it (Windows PowerShell):

**A) With the CSV file**
1. Sign in at https://data.gov.in (free) and download the "All India Pincode Directory" CSV.
2. `python manage.py load_pincodes --file "C:\Users\<you>\Downloads\<file>.csv"`
   (several `--file` values are fine if you download it in parts)

**B) Let it download** (needs a free API key from data.gov.in → My Account)
1. Put `DATA_GOV_IN_API_KEY=<your key>` in `.env`
2. `python manage.py load_pincodes --fetch --save pincodes.csv`
   (about 165 calls, a few minutes; `--save` keeps a copy so next time you can use `--file pincodes.csv`)

Add `--dry-run` to see the counts without saving.

Rules:
- Safe to run many times: only missing rows are added. Nothing is changed or deleted, so admin edits
  (e.g. a pincode switched off) are kept. Run it again later to pick up new pincodes.
- Rows with a bad pincode or an unknown state are skipped and counted in the summary.
- A district that was renamed by India Post (e.g. Aurangabad → Chhatrapati Sambhajinagar) arrives as a
  new city; the old one stays. Admin can switch the old one off (`is_active=false`).
- Once the full list is in, you can set `PINCODE_STRICT=true` in `.env`.

I could not bundle the data file itself: my build environment cannot download from data.gov.in. The
command reads the official file directly, so you always get the current list.

## 2. `seed_demo`: demo logins and data (local only)
```powershell
python manage.py seed_demo            # add (running it again adds nothing)
python manage.py seed_demo --reset    # remove + add again (fresh dates)
python manage.py seed_demo --clear    # remove all demo data
```
**Password for every login: `Demo@12345`**

| Login | What it shows |
|---|---|
| admin@demo.com | admin (superuser) |
| supplier1@demo.com | Shree Photo Studio, Pune: photography + video listings, quotes, a 5-star review with reply, a help ticket |
| supplier2@demo.com | Sur Sangam Band, Mumbai: band + DJ, a waiting lead, a completed job |
| supplier3@demo.com | Annapurna Caterers, Nagpur: catering, a confirmed booking |
| supplier4@demo.com | Rangoli Decorators, Nashik: decoration + lighting |
| supplier5@demo.com | Glow Makeup Artistry, Thane: **waiting for approval** (no plan, listing pending) |
| customer1@demo.com | a DRAFT and a CANCELLED request |
| customer2@demo.com | a SUBMITTED request + an open help ticket |
| customer3@demo.com | SUPPLIERS_CONTACTED: one quote, one lead waiting |
| customer4@demo.com | CONFIRMED (connected to the caterer) |
| customer5@demo.com | COMPLETED: one review given, one supplier still to review |

- Suppliers 1-4 get the 3-month plan (added by admin), so their 8 listings are live in browse.
- **Your 3 existing users are not touched.** Ids are never written in the code: new rows simply take the
  next free ids (with your 3 users, the demo users start at id 4).
- No files or images (photos, KYC, listing media stay empty).
- It runs `seed_catalog` and `seed_plans` first, so it works on an empty database too.
- It **refuses to run when `DJANGO_DEBUG=false`**, so the known passwords can never reach the live server.
- `--clear` removes only `@demo.com` users and everything they own.

## 3. Files
New: `events/india_post.py`, `events/management/commands/load_pincodes.py`,
`adminpanel/management/commands/seed_demo.py`, `scripts/test_batch_8.py`, this file.
Changed: `scripts/test_all.py` (batch 8 added), README (sections 1, 2, 11, 12), `.env.example` (`DATA_GOV_IN_API_KEY`).

## 4. Run
```powershell
python manage.py seed_demo
python scripts/test_all.py
```
