"""
Batch 10: City moved from the events app to the locations app.
The column and the table do not change; only Django's view of the link does.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0007_batch10_supplier_customer_profiles"),
        ("locations", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="customerprofile",
                    name="city",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="customer_profiles",
                        to="locations.city",
                    ),
                ),
                migrations.AlterField(
                    model_name="supplierprofile",
                    name="city",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="supplier_profiles",
                        to="locations.city",
                    ),
                ),
            ],
        ),
    ]
