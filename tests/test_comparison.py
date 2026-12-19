from datetime import timedelta

import pytest
from bs4 import BeautifulSoup
from django.urls import reverse
from django.utils import timezone

from prices.models import City, CollectionPoint, CollectionRun, PriceObservation, Product

pytestmark = pytest.mark.django_db


@pytest.fixture
def runs():
    result = []
    for name in ['Москва', 'Москва', 'Казань']:
        shop = CollectionPoint.objects.create(
            name=f'Магазин {len(result)}',
            city=City.objects.get_or_create(name=name)[0],
            context_confirmed=True,
            fulfillment='retail',
        )
        result.append(
            CollectionRun.objects.create(
                point=shop, status='partial', product_count=2, finished_at=timezone.now()
            )
        )
    return result


def offer(runs, prices, code='1', category='Молоко / Кефир'):
    product = Product.objects.create(source_id=code, name='Одинаковое название', category=category)
    return [
        PriceObservation.objects.create(
            point=run.point,
            run=run,
            product=product,
            price=price,
            unit='шт',
            package='1 л',
        )
        for run, price in zip(runs, prices, strict=True)
    ]


def test_comparison_counts_pairs_and_tied_minima(reader, runs):
    items = offer(runs, [100, 100, 200])
    items[0].old_price = 140
    items[0].save()
    offer(runs, [90, 90, 90], '2', 'Соки')
    page = reader.get(reverse('prices:analytics'))
    assert page.status_code == 200
    c = page.context
    assert (c['total'], c['different'], c['double'], c['without_discount']) == (2, 1, 1, 0)
    assert [(p['count'], p['total']) for p in c['pairs']] == [(0, 2), (2, 4)]
    assert [s['percent'] for s in c['stores']] == [100, 100, 0]
    assert c['page'][0]['cheapest'] == runs[0].point
    assert c['page'][0]['dearest'] == runs[2].point
    assert c['page'][0]['percent'] == 100
    assert reverse('prices:product', args=[items[0].product_id]) in page.content.decode()


def test_filters_use_selected_stores_and_category(reader, runs):
    offer(runs, [80, 90, 110])
    offer(runs, [145, 145, 160], '2', 'Соки')
    url = reverse('prices:analytics')
    points = [r.point_id for r in runs[:2]]
    c = reader.get(url, {'point': points[::-1], 'category': 'Соки'}).context
    assert c['total'] == 1 and not c['different']
    assert len(c['pairs']) == 1 and len(c['sections']) == 2
    c = reader.get(url, {'point': points[::-1]}).context
    assert c['without_discount'] == 1
    assert c['page'][0]['cheapest'] == runs[0].point
    assert c['page'][0]['gap'] == 10
    for data in [{'filter': '1'}, {'point': [points[0], points[0], 'invalid']}]:
        response = reader.get(url, data)
        assert not response.context.get('total')
        assert 'Выберите хотя бы два' in response.content.decode()


@pytest.mark.parametrize(
    'field,value',
    [
        ('available', False),
        ('conditional', True),
        ('unit', 'кг'),
        ('package', '2 л'),
        ('timestamp_origin', 'demo_timeline'),
        ('price', None),
        ('quality_note', 'Ошибка'),
    ],
)
def test_exclude_incomparable_goods(reader, runs, field, value):
    item = offer(runs, [80, 90, 100])[1]
    PriceObservation.objects.filter(pk=item.pk).update(**{field: value})
    assert reader.get(reverse('prices:analytics')).context['total'] == 0


def test_comparison_uses_latest_real_snapshot_without_filling_gaps(reader, runs):
    offer(runs, [79, 89, 99])
    now = timezone.now()
    for i, run in enumerate(runs):
        run.finished_at = now - timedelta(hours=i * 2)
        run.save()
    latest = CollectionRun.objects.create(
        point=runs[0].point,
        finished_at=now + timedelta(minutes=1),
        status='success',
        product_count=1,
    )
    url = reverse('prices:analytics')
    assert reader.get(url).context['total'] == 0
    latest.context_snapshot = {'demo_timeline': {}}
    latest.save()
    assert reader.get(url).context['total'] == 1
    runs[2].finished_at = now - timedelta(days=2)
    runs[2].save()
    assert reader.get(url).context['selected'] == [r.point_id for r in runs[:2]]
    runs[1].point.is_demo = True
    runs[1].point.save()
    assert 'хотя бы двух магазинов' in reader.get(url).content.decode()


def test_analytics_requires_login(client):
    assert client.get(reverse('prices:analytics')).status_code == 302


def test_price_pages_keep_filters_and_order(reader, runs):
    points = [run.point_id for run in runs[:2]]
    ids = [offer(runs, [100, 110, 150], str(i))[0].product_id for i in range(21)]
    highest = offer(runs, [100, 180, 190], '21')[0].product_id
    offer(runs, [100, 200, 300], '22', 'Соки')
    url = reverse('prices:analytics')
    filters = {'point': points, 'category': 'Молоко'}
    first = reader.get(url, filters)
    html = BeautifulSoup(first.content, 'html.parser')
    assert not html.select('.pair-chart')
    assert len(html.select('.gap-name')) == 20
    assert [int(box['value']) for box in html.select('#shop-picker input:checked')] == points
    link = html.select_one('a[aria-label="Следующая страница"]')['href']
    assert link.endswith('page=2#differences')
    second = reader.get(url + link)
    assert second.context['selected'] == points
    assert second.context['category'] == 'Молоко'
    assert second.context['different'] == first.context['different'] == 22
    assert [g['id'] for res in (first, second) for g in res.context['page']] == [highest, *ids]
    for value, expected in [('abc', 1), ('999', 2)]:
        result = reader.get(url, {**filters, 'page': value})
        assert result.context['page'].number == expected
