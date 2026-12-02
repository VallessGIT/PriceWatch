from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0009_priceobservation_source_details_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='collectionpoint',
            name='full_catalog',
            field=models.BooleanField(default=False, verbose_name='Все разделы каталога'),
        ),
        migrations.AddField(
            model_name='collectionpoint',
            name='is_demo',
            field=models.BooleanField(
                default=False, editable=False, verbose_name='Демонстрационные данные'
            ),
        ),
        migrations.AddField(
            model_name='collectionrun',
            name='heartbeat_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AlterField(
            model_name='collectionrun',
            name='status',
            field=models.CharField(
                choices=[
                    ('queued', 'В очереди'),
                    ('running', 'Выполняется'),
                    ('success', 'Завершено'),
                    ('partial', 'Собрано частично'),
                    ('failed', 'Ошибка'),
                ],
                default='queued',
                max_length=12,
                verbose_name='Статус',
            ),
        ),
        migrations.AlterField(
            model_name='collectionrun',
            name='trigger',
            field=models.CharField(
                choices=[
                    ('manual', 'Вручную'),
                    ('schedule', 'По расписанию'),
                    ('import', 'Импорт выгрузки'),
                    ('demo', 'Демонстрационные данные'),
                ],
                default='manual',
                max_length=12,
                verbose_name='Причина',
            ),
        ),
    ]
