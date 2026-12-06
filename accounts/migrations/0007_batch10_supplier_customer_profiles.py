"""
Batch 10: one sign-up for everyone. Every supplier is also a customer, so every
supplier account gets a customer profile (if it has none yet). Name, city,
address and pincode are copied from the supplier profile as a starting point.
No table or column changes.
"""

from django.db import migrations


def add_customer_profiles(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    CustomerProfile = apps.get_model("accounts", "CustomerProfile")
    SupplierProfile = apps.get_model("accounts", "SupplierProfile")

    suppliers = User.objects.filter(role="SUPPLIER", customer_profile__isnull=True)
    for user in suppliers.iterator():
        supplier = SupplierProfile.objects.filter(user=user).first()
        CustomerProfile.objects.create(
            user=user,
            full_name=(
                (supplier.owner_name if supplier else "")
                or f"{user.first_name} {user.last_name}".strip()
            )[:150],
            city_id=supplier.city_id if supplier else None,
            address=supplier.address if supplier else "",
            pincode=supplier.pincode if supplier else "",
        )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0006_batch9_register_otp"),
    ]

    operations = [
        # Going back leaves the customer profiles in place (they do no harm).
        migrations.RunPython(add_customer_profiles, migrations.RunPython.noop),
    ]
