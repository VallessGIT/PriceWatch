from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0003_check_existing_prices'),
    ]

    operations = [
        migrations.AddField(
            model_name='collectionschedule',
            name='ends_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Отключить после'),
        ),
    ]
