"""
Batch 10: the location master moves from the events app to this app.

The tables stay exactly as they are (events_state, events_city, events_pincode):
this migration only tells Django the models now belong to "locations".
Nothing is created, copied or deleted in the database. Django's content types
(used by permissions and the admin log) are renamed to the new app.
"""
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models

MODELS = ("state", "city", "pincode")


def move_content_types(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    for model in MODELS:
        if not ContentType.objects.filter(app_label="locations", model=model).exists():
            ContentType.objects.filter(app_label="events", model=model).update(app_label="locations")


def move_content_types_back(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    for model in MODELS:
        if not ContentType.objects.filter(app_label="events", model=model).exists():
            ContentType.objects.filter(app_label="locations", model=model).update(app_label="events")


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        ("events", "0003_batch7_location_master"),  # the tables are made there
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="State",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        ("name", models.CharField(max_length=100, unique=True)),
                        ("code", models.CharField(max_length=5, unique=True)),
                        ("gst_code", models.CharField(blank=True, max_length=2)),
                        ("is_active", models.BooleanField(default=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                    ],
                    options={
                        "db_table": "events_state",
                        "ordering": ["name"],
                    },
                ),
                migrations.CreateModel(
                    name="City",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        ("name", models.CharField(max_length=100)),
                        ("is_active", models.BooleanField(default=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "state",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="cities",
                                to="locations.state",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name_plural": "cities",
                        "db_table": "events_city",
                        "ordering": ["name"],
                    },
                ),
                migrations.CreateModel(
                    name="Pincode",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "code",
                            models.CharField(
                                db_index=True,
                                max_length=6,
                                validators=[
                                    django.core.validators.RegexValidator(
                                        "^[1-9][0-9]{5}$", "Enter a valid 6-digit pincode."
                                    )
                                ],
                            ),
                        ),
                        ("area_name", models.CharField(blank=True, max_length=150)),
                        ("is_active", models.BooleanField(default=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "city",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="pincodes",
                                to="locations.city",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "events_pincode",
                        "ordering": ["code", "area_name"],
                        "constraints": [
                            models.UniqueConstraint(
                                fields=("code", "city", "area_name"),
                                name="unique_pincode_area_per_city",
                            )
                        ],
                    },
                ),
                migrations.AddConstraint(
                    model_name="city",
                    constraint=models.UniqueConstraint(
                        fields=("name", "state"), name="unique_city_name_per_state"
                    ),
                ),
            ],
        ),
        migrations.RunPython(move_content_types, move_content_types_back),
    ]
