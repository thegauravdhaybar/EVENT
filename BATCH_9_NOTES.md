# Batch 9: email OTP before registration

Sign-up now proves the email **before** the account is created:

```
1. POST auth/register/otp/send/     {"email"}                 -> code emailed
2. POST auth/register/otp/verify/   {"email", "otp"}          -> {"otp_token", "otp_token_expires_at"}
3. POST auth/register/customer/     {"email", "password", "otp_token", "phone"?, "full_name"?}
   POST auth/register/supplier/     (same body)               -> account created, is_verified = true
```

**2 new APIs** (public, no login). 1 migration. Nothing removed.

## What changed
- `OTPChallenge` (accounts):
  - `user` is now optional (`null=True, blank=True`). A sign-up code is sent before the user exists.
  - New `email` field: the address the code was sent to. Sign-up codes are found by email.
  - New purpose `REGISTER` (besides `VERIFY_ACCOUNT` and `RESET_PASSWORD`).
  - New `token_hash` + `verified_at`: after step 2 a one-time `otp_token` is made; only its hash is stored.
  - **After register, the OTP row is linked to the new user** (`user` filled in).
  - The migration fills `email` on old rows from their user. It also runs backwards.
- Register (`auth/register/customer/` and `.../supplier/`) takes `otp_token` and the new account starts
  **verified**. Without a valid token it answers 400 `errors.otp_token`.
- The token works **once**, only for **the same email**, for `REGISTER_TOKEN_MINUTES` (30). If register fails
  for another reason (weak password, bad phone), the token is not used up: fix and send again.
- Step 1 answers 400 `errors.email` if the email already has an account (offer Login / Forgot password).
- Same safety as the other codes: 6 digits, 10 minutes, 5 wrong tries, wait 60 s before a resend,
  rate limit `THROTTLE_OTP`, only hashes stored.

## Settings (`.env`, optional)
| Name | Default | Meaning |
|---|---|---|
| `REGISTER_OTP_REQUIRED` | `true` | `true`: register needs the `otp_token`. `false`: register works without it (account starts unverified, verify later with `auth/otp/send/` + `auth/otp/verify/`). A token sent anyway is still checked. |
| `REGISTER_TOKEN_MINUTES` | `30` | how long the `otp_token` from step 2 works |

## Forgot password (already there since batch 1, unchanged)
```
1. POST auth/password/forgot/   {"email"}                          -> code emailed (always 200, even for unknown emails)
2. POST auth/password/reset/    {"email", "otp", "new_password"}   -> password changed, other devices logged out
```
It uses the same OTP table (purpose `RESET_PASSWORD`), now also storing the email. A sign-up code
can never be used to reset a password.

## Old "verify my account" APIs
`POST auth/otp/send/` and `auth/otp/verify/` (logged in) stay, for accounts made before this batch
or when `REGISTER_OTP_REQUIRED=false`. New accounts don't need them.

## Frontend changes
- Register screen becomes 3 steps (see `accounts/ui_instructions/customer.txt` and `supplier.txt`, section 1).
- The "verify your email" banner is only needed for old accounts (`user.is_verified == false`).

## Tests
- New `scripts/test_batch_9.py` (22 tests): flow for customer and supplier, row linked to the user,
  wrong / expired / locked codes, resend wait, token once only, token tied to its email, token expiry,
  failed register keeps the token, the `REGISTER_OTP_REQUIRED` switch, forgot password, old verify APIs.
- `test_batch_5.py` full end-to-end flow now signs up with the OTP steps.
- `test_batch_1.py` registration tests run with `REGISTER_OTP_REQUIRED=false` (they test the other register rules).

## Files
New: `accounts/migrations/0006_batch9_register_otp.py`, `scripts/test_batch_9.py`, this file.
Changed: `accounts/models.py`, `accounts/services.py`, `accounts/serializers.py`, `accounts/views.py`,
`accounts/urls.py`, `accounts/ui_instructions/customer.txt` + `supplier.txt`, `config/settings.py`,
`.env.example`, `README.md`, `scripts/test_all.py`, `scripts/test_batch_1.py`, `scripts/test_batch_5.py`.

## Run
```powershell
python manage.py migrate
python scripts/test_all.py
```
