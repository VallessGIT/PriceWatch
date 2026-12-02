from django.db import migrations, models


def migrate_browser(apps, schema_editor):
    apps.get_model('prices', 'CollectionPoint').objects.filter(transport='browser').update(
        transport='selenium'
    )


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0012_product_limit'),
    ]

    operations = [
        migrations.RunPython(migrate_browser, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='collectionrun',
            name='heartbeat_at',
        ),
        migrations.RemoveField(
            model_name='collectionrun',
            name='lease_digest',
        ),
        migrations.AlterField(
            model_name='collectionpoint',
            name='transport',
            field=models.CharField(
                choices=[
                    ('http', 'HTTP + BeautifulSoup'),
                    ('selenium', 'Selenium + BeautifulSoup'),
                    ('browser_api', 'Selenium + parser/API'),
                ],
                default='http',
                max_length=12,
                verbose_name='Способ сбора',
            ),
        ),
    ]
