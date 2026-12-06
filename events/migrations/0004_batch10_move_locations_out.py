"""
Batch 10: State, City and Pincode moved to the locations app
(see locations/migrations/0001_initial.py). Here Django forgets them in the
events app. The tables are NOT dropped: the locations app now owns them.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0003_batch7_location_master"),
        ("locations", "0001_initial"),
        # Every link to events.City must point to locations.City first.
        ("accounts", "0008_batch10_city_to_locations"),
        ("event_requests", "0004_batch10_city_to_locations"),
        ("listings", "0002_batch10_city_to_locations"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.RemoveConstraint(model_name="city", name="unique_city_name_per_state"),
                migrations.RemoveConstraint(model_name="pincode", name="unique_pincode_area_per_city"),
                migrations.RemoveField(model_name="city", name="state"),
                migrations.RemoveField(model_name="pincode", name="city"),
                migrations.DeleteModel(name="State"),
                migrations.DeleteModel(name="City"),
                migrations.DeleteModel(name="Pincode"),
            ],
        ),
    ]
