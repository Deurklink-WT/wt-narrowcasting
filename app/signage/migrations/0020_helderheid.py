import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("signage", "0019_dia_overgang"),
    ]

    operations = [
        migrations.AddField(
            model_name="screen",
            name="brightness",
            field=models.PositiveSmallIntegerField(
                blank=True,
                help_text="0 is het donkerst, 100 het felst. Leeg laten wijzigt het scherm niet. Gaat via het Samsung-protocol (MDC), hetzelfde als aan/uit.",
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
                verbose_name="helderheid",
            ),
        ),
    ]
