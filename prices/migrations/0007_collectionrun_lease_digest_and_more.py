from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0006_alter_collectionpoint_fulfillment'),
    ]

    operations = [
        migrations.AddField(
            model_name='collectionrun',
            name='lease_digest',
            field=models.CharField(blank=True, editable=False, max_length=64),
        ),
        migrations.AlterField(
            model_name='collectionpoint',
            name='transport',
            field=models.CharField(
                choices=[
                    ('http', 'HTTP + BeautifulSoup'),
                    ('selenium', 'Selenium + BeautifulSoup'),
                    ('browser', 'Chrome + BeautifulSoup'),
                ],
                default='http',
                max_length=12,
                verbose_name='Способ сбора',
            ),
        ),
    ]
