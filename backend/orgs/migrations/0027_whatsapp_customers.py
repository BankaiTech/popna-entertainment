import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orgs", "0026_sms_enabled"),
    ]

    operations = [
        migrations.AddField(
            model_name="organization",
            name="whatsapp_customers_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="organization",
            name="customer_whatsapp_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="organization",
            name="whatsapp_reminder_days",
            field=models.PositiveSmallIntegerField(default=3, validators=[
                django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(4)]),
        ),
    ]
