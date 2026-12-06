"""
Batch 7: location master.

1. New State table.
2. City.state was text ("Maharashtra"). It becomes a link to State.
   Every existing state text becomes a State row (known Indian states get
   their GST codes), and every city is linked to it. No city is lost.
3. New Pincode table.
"""
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


def make_code(name, used):
    """A short unique code for a state name we do not know (admin can edit it)."""
    letters = "".join(word[0] for word in name.split() if word[:1].isalpha()).upper() or "XX"
    code, number = letters[:5], 1
    while code in used:
        number += 1
        code = f"{letters[:3]}{number}"
    return code


def states_from_text(apps, schema_editor):
    from locations.india_states import INDIA_STATES

    State = apps.get_model("events", "State")
    City = apps.get_model("events", "City")
    known = {name.lower(): (name, code, gst) for name, code, gst in INDIA_STATES}
    used = set(State.objects.values_list("code", flat=True))

    by_text = {}
    for city in City.objects.all():
        text = (city.state or "").strip() or "Unknown"
        key = text.lower()
        if key not in by_text:
            name, code, gst = known.get(key, (text, None, ""))
            state = State.objects.filter(name__iexact=name).first()
            if state is None:
                if code is None or code in used:
                    code = make_code(name, used)
                state = State.objects.create(name=name, code=code, gst_code=gst)
                used.add(code)
            by_text[key] = state
        city.state_link = by_text[key]
        city.save(update_fields=["state_link"])


def text_from_states(apps, schema_editor):
    City = apps.get_model("events", "City")
    for city in City.objects.select_related("state_link"):
        city.state = city.state_link.name
        city.save(update_fields=["state"])


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0002_batch1_catalog"),
    ]

    operations = [
        migrations.CreateModel(
            name="State",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100, unique=True)),
                ("code", models.CharField(max_length=5, unique=True)),
                ("gst_code", models.CharField(blank=True, max_length=2)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.AddField(
            model_name="city",
            name="state_link",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="cities", to="events.state"
            ),
        ),
        migrations.RunPython(states_from_text, text_from_states),
        migrations.RemoveConstraint(model_name="city", name="unique_city_per_state"),
        migrations.RemoveField(model_name="city", name="state"),
        migrations.RenameField(model_name="city", old_name="state_link", new_name="state"),
        migrations.AlterField(
            model_name="city",
            name="state",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="cities", to="events.state"
            ),
        ),
        migrations.AddConstraint(
            model_name="city",
            constraint=models.UniqueConstraint(fields=("name", "state"), name="unique_city_name_per_state"),
        ),
        migrations.CreateModel(
            name="Pincode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "code",
                    models.CharField(
                        db_index=True, max_length=6,
                        validators=[django.core.validators.RegexValidator(
                            "^[1-9][0-9]{5}$", "Enter a valid 6-digit pincode."
                        )],
                    ),
                ),
                ("area_name", models.CharField(blank=True, max_length=150)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "city",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="pincodes", to="events.city"
                    ),
                ),
            ],
            options={
                "ordering": ["code", "area_name"],
                "constraints": [
                    models.UniqueConstraint(fields=("code", "city", "area_name"), name="unique_pincode_area_per_city")
                ],
            },
        ),
    ]
