from django.db import migrations, models


def existing_photos(apps, schema_editor):
    Product = apps.get_model('prices', 'Product')
    Product.objects.exclude(image='').update(image_downloaded_source=models.F('image_source'))


class Migration(migrations.Migration):
    dependencies = [
        ('prices', '0010_collectionpoint_full_catalog_collectionpoint_is_demo_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='image_attempts',
            field=models.PositiveIntegerField(default=0, editable=False),
        ),
        migrations.AddField(
            model_name='product',
            name='image_downloaded_source',
            field=models.URLField(blank=True, editable=False, max_length=1000),
        ),
        migrations.AddField(
            model_name='product',
            name='image_last_attempt',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='product',
            name='image_retry_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.RunPython(existing_photos, migrations.RunPython.noop),
    ]
