"""
Batch 10: City moved from the events app to the locations app.
The column and the table do not change; only Django's view of the link does.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("event_requests", "0003_batch7_venue_address"),
        ("locations", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="eventrequest",
                    name="city",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="requests",
                        to="locations.city",
                    ),
                ),
            ],
        ),
    ]
