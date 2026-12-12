from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from prices.models import (
    City,
    CollectionPoint,
    CollectionRun,
    CollectionSchedule,
    PriceObservation,
    Product,
)
from prices.scraping import normalize_row
from prices.services import enqueue, enqueue_due, save_rows

pytestmark = pytest.mark.django_db


@pytest.fixture
def point():
    return CollectionPoint.objects.create(
        name='Магазин',
        city=City.objects.create(name='Казань'),
        address='Казань, Спартаковская, 6',
        context_marker='Спартаковская',
        fulfillment='retail',
        context_confirmed=True,
        source_store_id='2285',
        transport='browser_api',
        category_url='https://www.perekrestok.ru/shops/shop/51',
    )


def result(count=600):
    rows = [
        {
            'store_id': '2285',
            'name': f'Товар {i}',
            'plu': str(i + 1000),
            'product_url': f'https://www.perekrestok.ru/product/p--{i + 1000}',
            'price': '100.00',
            'price_regular': '100.00',
            'price_discount': None,
            'is_available': 1,
            'uom': 'PCE',
            'package': '1 шт',
            'category_top': f'Раздел {i % 20}',
            'category': 'Категория',
        }
        for i in range(count)
    ]
    return {
        'rows': rows,
        'meta': {
            'city': 'Казань',
            'storeId': '2285',
            'address': 'Казань, Спартаковская, 6',
            'params': {'mode': 'store'},
            'products_total': count,
            'failed': [],
            'truncated': [],
            'sections': [f'Раздел {i}' for i in range(20)],
        },
    }


def test_full_catalog_is_saved_in_batches_with_context_and_replay_protection(monkeypatch, point):
    from prices.services import process_run

    monkeypatch.setattr('prices.scraping.browser_collect', lambda point: result())
    run = enqueue(point)
    with CaptureQueriesContext(connection) as queries:
        process_run(run)
    assert run.status == 'success', run.error
    assert len(queries) < 80
    assert PriceObservation.objects.count() == 600 and Product.objects.count() == 600
    assert Product.objects.get(source_id='1000').search_name == 'товар 0'
    process_run(run)
    assert PriceObservation.objects.count() == 600
    product = Product.objects.get(source_id='1000')
    product.description = 'Подробное описание, которое нужно сохранить'
    product.save()
    next_result = result()
    for row in next_result['rows']:
        row['price'] = row['price_regular'] = '101.00'
    monkeypatch.setattr('prices.scraping.browser_collect', lambda point: next_result)
    process_run(enqueue(point))
    assert PriceObservation.objects.count() == 1200
    product.refresh_from_db()
    assert product.description == 'Подробное описание, которое нужно сохранить'
    assert not PriceObservation.objects.exclude(source_details={}).exists()


def test_partial_full_catalog_is_visible_but_marked_partial(monkeypatch, point):
    from prices.services import process_run

    data = result(1)
    data['meta']['failed'] = [{'id': 'c20', 'error': 'timeout'}]
    monkeypatch.setattr('prices.scraping.browser_collect', lambda point: data)
    run = enqueue(point)
    process_run(run)
    assert run.status == 'partial'
    assert run.context_snapshot['observed']['failed']


def test_changed_address_discards_pending_result(monkeypatch, point):
    from prices.services import process_run

    def capture(point):
        CollectionPoint.objects.filter(pk=point.pk).update(address='Другой адрес')
        return result(1)

    monkeypatch.setattr('prices.scraping.browser_collect', capture)
    run = enqueue(point)
    process_run(run)
    assert run.status == 'failed'
    assert not PriceObservation.objects.exists()


def test_busy_schedule_starts_next_cycle_as_soon_as_previous_is_finished(point):
    before = timezone.now() - timedelta(minutes=1)
    schedule = CollectionSchedule.objects.create(
        point=point, enabled=True, interval_minutes=5, next_run_at=before
    )
    run = enqueue(point)
    enqueue_due()
    schedule.refresh_from_db()
    assert schedule.next_run_at == before
    run.status = 'success'
    run.save()
    enqueue_due()
    assert CollectionRun.objects.filter(point=point, status='queued').count() == 1


def test_demo_history_is_separate_labelled_idempotent_and_never_scraped(point, reader):
    row = normalize_row(
        {
            'name': 'Товар',
            'url': 'https://www.perekrestok.ru/product/p--1000',
            'price': '100',
            'unit': 'шт',
            'category': 'Раздел / Категория',
        }
    )
    save_rows(enqueue(point), [row], timezone.now())
    original = list(point.observations.values('id', 'price', 'observed_at'))
    call_command('create_demo_history', source_point=point.pk, products=1)
    demo = CollectionPoint.objects.get(is_demo=True)
    assert demo.observations.count() == 10
    assert demo.observations.values('price').distinct().count() > 1
    assert set(demo.observations.values_list('timestamp_origin', flat=True)) == {'demo'}
    assert list(point.observations.values('id', 'price', 'observed_at')) == original
    with pytest.raises(ValueError, match='Демо'):
        enqueue(demo)
    call_command('create_demo_history', source_point=point.pk, products=1)
    assert demo.observations.count() == 10
    response = reader.get(
        reverse('prices:product', args=[Product.objects.get(source_id='1000').pk]),
        {'point': demo.pk},
    )
    assert '>Демо</option>' in response.content.decode()
    assert 'Демонстрационные данные' not in response.content.decode()
    assert 'Демонстрационный сценарий' not in response.content.decode()
    assert response.context['stats']['count'] == 10
    assert reader.get(reverse('home')).context['point'] == point
