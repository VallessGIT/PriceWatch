from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from prices.analytics import summarize
from prices.models import CollectionPoint, PriceObservation, Product
from prices.scraping import normalize_row
from prices.services import enqueue, save_rows

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    'url',
    [
        'https://catalog-images.x5static.net/product/123-main/800x800.jpeg?updated_at=1',
        'https://tsx.x5static.net/i/photo.webp',
    ],
)
def test_browser_gets_product_photo_directly_from_cdn(reader, url):
    point = CollectionPoint.objects.create(name='Магазин', transport='browser_api')
    row = normalize_row(
        {
            'name': 'Молоко',
            'url': 'https://www.perekrestok.ru/product/p--123',
            'price': '89.90',
            'image_source': url,
        }
    )
    save_rows(enqueue(point), [row], timezone.now())
    product = Product.objects.get()
    assert product.image_source == url
    for page in [reverse('home'), reverse('prices:product', args=[product.pk])]:
        html = reader.get(page, {'point': point.pk}).content.decode()
        assert f'src="{url}" referrerpolicy="no-referrer"' in html


@pytest.mark.parametrize(
    'url',
    [
        '',
        'http://catalog-images.x5static.net/product/image.jpg',
        'https://catalog-images.x5static.net.example.org/product/1.webp',
        'https://tsx.x5static.net/i/' + 'a' * 1000,
    ],
)
def test_missing_or_untrusted_photo_uses_placeholder(url):
    assert Product(image_source=url).photo_url == '/static/prices/product-placeholder.svg'


def test_inconsistent_price_is_preserved_but_excluded_from_analytics(reader):
    point = CollectionPoint.objects.create(name='Магазин', transport='browser_api')
    row = normalize_row(
        {
            'name': 'Блины',
            'url': 'https://www.perekrestok.ru/product/bliny--58625',
            'price': '559.99',
            'old_price': '55999',
            'unit_price': '409,99 ₽/шт',
        }
    )
    save_rows(enqueue(point), [row], timezone.now())
    item = PriceObservation.objects.get()
    assert item.price == Decimal('559.99') and item.old_price == Decimal('55999.00')
    assert item.quality_note
    assert summarize([item])['count'] == 0
    assert 'Цена требует проверки' in reader.get(reverse('home')).content.decode()
