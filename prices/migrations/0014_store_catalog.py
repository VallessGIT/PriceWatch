from django.db import migrations


def use_catalog(apps, schema_editor):
    points = apps.get_model('prices', 'CollectionPoint').objects.filter(
        transport='selenium',
        is_demo=False,
        context_confirmed=True,
        fulfillment='retail',
        city__name='Казань',
    )
    for page in ('48', '50', '51', '52', '56', '57', '58', '59'):
        points.filter(category_url=f'https://www.perekrestok.ru/shops/shop/{page}').update(
            transport='browser_api', source_store_id='2285' if page == '51' else ''
        )


class Migration(migrations.Migration):
    dependencies = [('prices', '0013_automatic_collection')]
    operations = [
        migrations.RunPython(use_catalog, migrations.RunPython.noop),
        migrations.RemoveField(model_name='collectionpoint', name='product_limit'),
        migrations.RemoveField(model_name='collectionpoint', name='full_catalog'),
    ]
