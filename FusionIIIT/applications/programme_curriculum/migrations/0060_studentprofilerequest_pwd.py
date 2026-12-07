from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('programme_curriculum', '0059_studentprofilerequest'),
    ]

    operations = [
        migrations.AddField(
            model_name='studentprofilerequest',
            name='pwd',
            field=models.CharField(blank=True, max_length=3, null=True),
        ),
        migrations.AddField(
            model_name='studentprofilerequest',
            name='pwd_category',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='studentprofilerequest',
            name='pwd_category_remarks',
            field=models.TextField(blank=True, null=True),
        ),
    ]
