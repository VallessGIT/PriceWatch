from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0004_collectionschedule_ends_at'),
    ]

    operations = [
        migrations.AddField(
            model_name='collectionpoint',
            name='source_store_id',
            field=models.CharField(
                blank=True, max_length=100, verbose_name='ID магазина источника'
            ),
        ),
        migrations.AddField(
            model_name='priceobservation',
            name='correction',
            field=models.JSONField(
                blank=True, default=dict, verbose_name='Исходные значения и причина исправления'
            ),
        ),
    ]
