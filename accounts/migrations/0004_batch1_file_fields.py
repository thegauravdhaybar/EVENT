import accounts.models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_batch1_profiles_kyc_otp"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="photo",
            field=models.FileField(blank=True, max_length=255, null=True, upload_to="profile/"),
        ),
        migrations.RenameField(
            model_name="supplierdocument",
            old_name="file_key",
            new_name="file",
        ),
        migrations.AlterField(
            model_name="supplierdocument",
            name="file",
            field=models.FileField(max_length=255, upload_to=accounts.models.kyc_upload_path),
        ),
    ]
