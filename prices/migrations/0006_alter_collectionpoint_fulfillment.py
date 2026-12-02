from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0005_collectionpoint_source_store_id_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='collectionpoint',
            name='fulfillment',
            field=models.CharField(
                choices=[
                    ('unknown', 'Не подтвержден'),
                    ('delivery', 'Доставка'),
                    ('pickup', 'Самовывоз'),
                    ('retail', 'В магазине'),
                ],
                default='unknown',
                max_length=12,
                verbose_name='Способ получения',
            ),
        ),
    ]
