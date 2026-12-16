import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("baseline", "0047_alter_livelihoodzonebaselinecorrection_worksheet_name_graphs"),
    ]

    operations = [
        migrations.AlterField(
            model_name="livelihoodzone",
            name="code",
            field=models.CharField(
                help_text="Primary identifier for the Livelihood Zone",
                max_length=25,
                primary_key=True,
                serialize=False,
                validators=[
                    django.core.validators.RegexValidator(
                        inverse_match=True,
                        message="~ is a reserved character and cannot be used in a code. Use - instead, e.g. MG16-2025.",
                        regex="~",
                    )
                ],
                verbose_name="code",
            ),
        ),
    ]
