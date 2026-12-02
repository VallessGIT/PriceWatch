from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('prices', '0015_shop')]
    operations = [
        migrations.AddField(
            model_name='collectionpoint',
            name='coordinates',
            field=models.JSONField(
                blank=True, null=True, verbose_name='Координаты поиска магазина'
            ),
        ),
    ]
