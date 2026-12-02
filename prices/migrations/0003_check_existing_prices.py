import re
from decimal import Decimal

from django.db import migrations


def check_prices(apps, schema_editor):
    Observation = apps.get_model('prices', 'PriceObservation')
    for item in Observation.objects.exclude(price=None).iterator():
        match = re.fullmatch(r'([\d\s.,]+)\s*₽\s*/\s*шт', item.unit_price.strip())
        if match and Decimal(re.sub(r'\s', '', match.group(1)).replace(',', '.')) != item.price:
            Observation.objects.filter(pk=item.pk).update(
                quality_note='Цена расходится с ценой за штуку в исходных данных.'
            )


class Migration(migrations.Migration):
    dependencies = [('prices', '0002_priceobservation_quality_note_product_image_and_more')]
    operations = [migrations.RunPython(check_prices, migrations.RunPython.noop)]
