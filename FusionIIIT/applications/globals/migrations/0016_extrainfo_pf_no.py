from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('globals', '0015_user_status_choices'),
    ]

    operations = [
        migrations.AddField(
            model_name='extrainfo',
            name='pf_no',
            field=models.CharField(blank=True, max_length=20, null=True, unique=True),
        ),
    ]
