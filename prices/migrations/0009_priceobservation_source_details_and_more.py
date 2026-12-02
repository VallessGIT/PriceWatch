from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0008_alter_collectionpoint_transport'),
    ]

    operations = [
        migrations.AddField(
            model_name='priceobservation',
            name='source_details',
            field=models.JSONField(
                blank=True, default=dict, verbose_name='Данные цены из источника'
            ),
        ),
        migrations.AlterField(
            model_name='collectionpoint',
            name='transport',
            field=models.CharField(
                choices=[
                    ('http', 'HTTP + BeautifulSoup'),
                    ('selenium', 'Selenium + BeautifulSoup'),
                    ('browser', 'Selenium + Chrome (Windows)'),
                    ('browser_api', 'Selenium + parser/API'),
                ],
                default='http',
                max_length=12,
                verbose_name='Способ сбора',
            ),
        ),
    ]
