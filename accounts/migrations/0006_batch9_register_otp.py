"""
Batch 9: email OTP before registration (send -> verify -> register).
OTPChallenge.user becomes optional, and every row gets the email it was sent to.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def fill_emails(apps, schema_editor):
    OTPChallenge = apps.get_model("accounts", "OTPChallenge")
    for challenge in OTPChallenge.objects.filter(email="", user__isnull=False).select_related("user"):
        challenge.email = challenge.user.email
        challenge.save(update_fields=["email"])


def drop_signup_codes(apps, schema_editor):
    # Going back: sign-up codes have no user, and the old table needs one.
    apps.get_model("accounts", "OTPChallenge").objects.filter(user__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_batch7_profile_location"),
    ]

    operations = [
        migrations.AddField(
            model_name="otpchallenge",
            name="email",
            field=models.EmailField(blank=True, db_index=True, max_length=254),
        ),
        migrations.AddField(
            model_name="otpchallenge",
            name="token_hash",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name="otpchallenge",
            name="verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="otpchallenge",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("REGISTER", "Register"),
                    ("VERIFY_ACCOUNT", "Verify account"),
                    ("RESET_PASSWORD", "Reset password"),
                ],
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="otpchallenge",
            name="user",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="otp_challenges",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddIndex(
            model_name="otpchallenge",
            index=models.Index(
                fields=["email", "purpose", "is_used"],
                name="accounts_ot_email_41f064_idx",
            ),
        ),
        migrations.RunPython(fill_emails, drop_signup_codes),
    ]
