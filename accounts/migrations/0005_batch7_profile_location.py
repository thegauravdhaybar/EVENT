"""
Batch 7: customer and supplier profiles pick their city from the master.

profile.city was text ("Pune"). It becomes a link to events.City.
Each text is matched by name (case ignored). When it does not match any city,
the link stays empty and the old text is kept at the end of the address
("City: <text>") so nothing is lost; admin can then fix the profile.
Both profiles also get a pincode.
"""
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


def link_cities(apps, schema_editor):
    City = apps.get_model("events", "City")
    cities = {}
    for city in City.objects.order_by("-is_active", "id"):
        cities.setdefault(city.name.strip().lower(), city)

    for model_name in ("CustomerProfile", "SupplierProfile"):
        Profile = apps.get_model("accounts", model_name)
        for profile in Profile.objects.exclude(city=""):
            text = profile.city.strip()
            city = cities.get(text.lower())
            if city is not None:
                profile.city_link = city
                profile.save(update_fields=["city_link"])
            elif text:
                profile.address = f"{profile.address}\nCity: {text}".strip()
                profile.save(update_fields=["address"])


def text_from_links(apps, schema_editor):
    for model_name in ("CustomerProfile", "SupplierProfile"):
        Profile = apps.get_model("accounts", model_name)
        for profile in Profile.objects.filter(city_link__isnull=False).select_related("city_link"):
            profile.city = profile.city_link.name
            profile.save(update_fields=["city"])


PINCODE = models.CharField(
    blank=True,
    max_length=6,
    validators=[django.core.validators.RegexValidator("^[1-9][0-9]{5}$", "Enter a valid 6-digit pincode.")],
)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_batch1_file_fields"),
        ("events", "0003_batch7_location_master"),
    ]

    operations = [
        # Old text column must allow blank so the reverse step can work on it.
        migrations.AlterField(
            model_name="supplierprofile", name="city", field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="customerprofile",
            name="city_link",
            field=models.ForeignKey(
                null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="+", to="events.city",
            ),
        ),
        migrations.AddField(
            model_name="supplierprofile",
            name="city_link",
            field=models.ForeignKey(
                null=True, blank=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="events.city",
            ),
        ),
        migrations.RunPython(link_cities, text_from_links),
        migrations.RemoveField(model_name="customerprofile", name="city"),
        migrations.RemoveField(model_name="supplierprofile", name="city"),
        migrations.RenameField(model_name="customerprofile", old_name="city_link", new_name="city"),
        migrations.RenameField(model_name="supplierprofile", old_name="city_link", new_name="city"),
        migrations.AlterField(
            model_name="customerprofile",
            name="city",
            field=models.ForeignKey(
                null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="customer_profiles", to="events.city",
            ),
        ),
        migrations.AlterField(
            model_name="supplierprofile",
            name="city",
            field=models.ForeignKey(
                null=True, blank=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="supplier_profiles", to="events.city",
            ),
        ),
        migrations.AddField(model_name="customerprofile", name="pincode", field=PINCODE),
        migrations.AddField(model_name="supplierprofile", name="pincode", field=PINCODE),
    ]
