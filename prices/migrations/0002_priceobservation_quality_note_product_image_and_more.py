from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='priceobservation',
            name='quality_note',
            field=models.CharField(blank=True, max_length=300, verbose_name='Проверка данных'),
        ),
        migrations.AddField(
            model_name='product',
            name='image',
            field=models.ImageField(blank=True, upload_to='products/', verbose_name='Фото'),
        ),
        migrations.AddField(
            model_name='product',
            name='image_error',
            field=models.CharField(blank=True, max_length=300, verbose_name='Ошибка загрузки фото'),
        ),
        migrations.AddField(
            model_name='product',
            name='image_source',
            field=models.URLField(blank=True, max_length=1000, verbose_name='Источник фото'),
        ),
    ]
