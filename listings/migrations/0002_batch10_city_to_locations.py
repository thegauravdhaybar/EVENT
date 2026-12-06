"""
Batch 10: City moved from the events app to the locations app.
The link table (listings_listing_cities) does not change; only Django's view of it does.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0001_initial"),
        ("locations", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="listing",
                    name="cities",
                    field=models.ManyToManyField(blank=True, related_name="listings", to="locations.city"),
                ),
            ],
        ),
    ]
