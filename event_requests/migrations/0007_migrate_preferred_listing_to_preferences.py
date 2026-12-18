from django.db import migrations


def forwards(apps, schema_editor):
    EventRequestItem = apps.get_model("event_requests", "EventRequestItem")
    Preference = apps.get_model("event_requests", "EventRequestItemSupplierPreference")
    for item in EventRequestItem.objects.filter(preferred_listing__isnull=False).iterator():
        Preference.objects.get_or_create(
            request_item=item,
            listing_id=item.preferred_listing_id,
            defaults={"priority": 1, "status": "PENDING"},
        )


def backwards(apps, schema_editor):
    Preference = apps.get_model("event_requests", "EventRequestItemSupplierPreference")
    Preference.objects.filter(priority=1).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("event_requests", "0006_eventrequest_sequential_acknowledged_and_more"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
