from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0007_collectionrun_lease_digest_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='collectionpoint',
            name='transport',
            field=models.CharField(
                choices=[
                    ('http', 'HTTP + BeautifulSoup'),
                    ('selenium', 'Selenium + BeautifulSoup'),
                    ('browser', 'Selenium + Chrome (Windows)'),
                ],
                default='http',
                max_length=12,
                verbose_name='Способ сбора',
            ),
        ),
    ]
