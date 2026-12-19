from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from prices import scraping
from prices.analytics import chart_png, frame_for, price_segments, smooth_path, summarize
from prices.models import (
    City,
    CollectionPoint,
    CollectionRun,
    CollectionSchedule,
    PriceObservation,
    Product,
)
from prices.services import (
    enqueue,
    enqueue_due,
    next_occurrence,
    process_run,
    recover_interrupted,
    save_rows,
    worker_lock,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def point():
    return CollectionPoint.objects.create(
        name='Тестовая точка',
        city=City.objects.create(name='Москва'),
        address='ул. Тестовая, 1',
        context_marker='Тестовая',
        context_confirmed=True,
        fulfillment='retail',
        source_store_id='123',
        transport='browser_api',
        category_url='https://www.perekrestok.ru/shops/shop/1',
    )


@pytest.fixture
def row():
    return scraping.normalize_row(
        {
            'name': 'Молоко 1л',
            'url': 'https://www.perekrestok.ru/product/moloko--123',
            'price': '89.90',
            'old_price': '109.90',
            'unit_price': '89,90 ₽/шт',
            'weight': '1 л',
        }
    )


def store(point, rows, at=None):
    run = enqueue(point)
    save_rows(run, rows, at or timezone.now())
    return run


@pytest.mark.parametrize('size', [2, 501])
def test_collection_preserves_series_and_quality(point, row, size):
    other = {**row, 'package': '2 л', 'price': Decimal('150.00'), 'description': ''}
    rows = [{**row, 'description': 'Молоко'}, other]
    rows.extend({**row, 'source_id': str(1000 + i)} for i in range(size - 2))
    run = store(point, rows)
    assert run.product_count == size
    assert Product.objects.count() == size - 1
    product = Product.objects.get(source_id=row['source_id'])
    assert product.description == 'Молоко'
    assert product.search_name == product.name.casefold()
    assert product.observations.get(package='2 л').quality_note
    assert not product.observations.get(package=row['package']).quality_note


def test_empty_iterator_cannot_complete_collection(point):
    with pytest.raises(ValueError, match='Сбор не вернул товаров'):
        store(point, iter(()))


def test_chart_skips_page_statistics(reader, point, row, monkeypatch):
    store(point, [row])
    monkeypatch.setattr('prices.views.summarize', lambda _: pytest.fail('Лишний расчет'))
    url = reverse('prices:chart', args=[Product.objects.get().pk])
    assert reader.get(url, {'point': point.pk}).status_code == 200


def test_catalog_skips_invalid_prices_and_other_packages(reader, point, row):
    now = timezone.now()
    store(point, [row], now)
    store(point, [{**row, 'package': '2 л'}], now)
    store(point, [{**row, 'price': Decimal('100.00')}], now)
    url = reverse('home')
    assert reader.get(url, {'point': point.pk}).context['products'][0].change is None
    store(point, [{**row, 'price': Decimal('79.90'), 'unit_price': '79,90 ₽/шт'}], now)
    assert reader.get(url, {'point': point.pk}).context['products'][0].change == Decimal('-10.00')


def test_price_and_old_price_are_separate(row):
    assert row['price'] == Decimal('89.90')
    assert row['old_price'] == Decimal('109.90')
    assert row['unit'] == 'шт'
    assert row['package'] == '1 л'


@pytest.mark.parametrize('bad', ['0', '-1', 'NaN', 'Infinity', '12.345', '12 и 15', '10000000000'])
def test_invalid_money_is_rejected(bad):
    with pytest.raises(ValueError):
        scraping.money(bad)


def test_missing_price_stays_missing(row):
    item = scraping.normalize_row({'url': row['url'], 'name': row['name']})
    assert item['price'] is None
    assert item['available'] is False


def test_conditional_price_has_conditions(row):
    item = scraping.normalize_row({**row, 'conditional': '1', 'promotion': 'По карте'})
    assert item['conditional']
    assert item['promotion'] == 'По карте'


@pytest.mark.parametrize(
    'url',
    [
        'http://www.perekrestok.ru/catalog/a',
        'https://evil.test/product/xx--1',
        'https://www.perekrestok.ru@127.0.0.1/product/xx--1',
        'https://www.perekrestok.ru/product/a--1?x=2',
        'https://www.perekrestok.ru/profile',
    ],
)
def test_only_source_urls_are_allowed(url):
    with pytest.raises(ValueError):
        scraping.validate_source_url(url)


def test_invalid_second_row_rolls_back_collection(point, row):
    run = enqueue(point)
    bad = {**row, 'source_id': '456', 'price': Decimal('-1')}
    with pytest.raises(IntegrityError):
        save_rows(run, [row, bad], timezone.now())
    assert not PriceObservation.objects.exists()
    assert not Product.objects.exists()


def test_contradictory_duplicates_are_rejected(point, row):
    run = enqueue(point)
    with pytest.raises(ValueError):
        save_rows(run, [row, {**row, 'price': Decimal('99.00')}], timezone.now())
    assert not PriceObservation.objects.exists()


def test_queue_blocks_parallel_and_duplicate_runs(point):
    run = enqueue(point)
    assert enqueue(point) is None
    run.status = 'running'
    run.save()
    assert enqueue(point) is None
    with pytest.raises(IntegrityError), transaction.atomic():
        CollectionRun.objects.create(point=point)


def test_worker_lock_prevents_second_process_owner():
    lock = 'test-collector'
    with worker_lock(lock), worker_lock('test-images'):
        with pytest.raises(RuntimeError):
            with worker_lock(lock):
                pass
    with worker_lock(lock):
        pass


def test_collection_and_failure_keep_old_prices(point, row, monkeypatch):
    context = {
        'store_id': point.source_store_id,
        'address': point.address,
        'failed': [],
        'truncated': [],
    }
    monkeypatch.setattr(scraping, 'collect', lambda point: ([row], context))
    run = enqueue(point)
    process_run(run)
    run.refresh_from_db()
    assert run.status == 'success' and run.product_count == 1
    old = PriceObservation.objects.get()
    monkeypatch.setattr(scraping, 'collect', Mock(side_effect=ValueError('HTTP 403')))
    failed = enqueue(point)
    process_run(failed)
    failed.refresh_from_db()
    assert failed.status == 'failed' and failed.error == 'HTTP 403'
    assert PriceObservation.objects.get().pk == old.pk
    assert enqueue(point) is not None


def test_changed_context_and_disabled_point_are_not_collected(point, monkeypatch):
    collect = Mock()
    monkeypatch.setattr(scraping, 'collect', collect)
    run = enqueue(point)
    point.address = 'Другой адрес'
    point.save()
    run = CollectionRun.objects.select_related('point__city').get(pk=run.pk)
    process_run(run)
    run.refresh_from_db()
    assert run.status == 'failed'
    assert 'Контекст' in run.error
    collect.assert_not_called()
    point.enabled = False
    point.save()
    with pytest.raises(ValueError):
        enqueue(point)


def test_restart_recovers_running_but_preserves_queue(point):
    running = enqueue(point)
    running.status = 'running'
    running.save()
    second = CollectionPoint.objects.create(name='Еще точка', transport='browser_api')
    queued = enqueue(second)
    assert recover_interrupted() == 1
    running.refresh_from_db()
    queued.refresh_from_db()
    assert running.status == 'failed' and running.finished_at
    assert queued.status == 'queued'
    assert enqueue(point)


def test_schedule_survives_reload_and_coalesces_missed_runs(point):
    now = timezone.now()
    schedule = CollectionSchedule.objects.create(
        point=point, enabled=True, interval_minutes=60, next_run_at=now - timedelta(days=3)
    )
    enqueue_due(now)
    enqueue_due(now)
    schedule.refresh_from_db()
    assert schedule.next_run_at == now + timedelta(hours=1)
    assert CollectionRun.objects.filter(trigger='schedule').count() == 1
    schedule.enabled = False
    schedule.next_run_at = now - timedelta(minutes=1)
    schedule.save()
    enqueue_due(now)
    assert CollectionRun.objects.count() == 1


def test_new_schedule_initializes_next_run_without_collecting(point):
    schedule = CollectionSchedule.objects.create(point=point, enabled=True, interval_minutes=15)
    now = timezone.now()
    enqueue_due(now)
    schedule.refresh_from_db()
    assert schedule.next_run_at == now + timedelta(minutes=15)
    assert CollectionRun.objects.count() == 0


def test_daily_schedule_uses_moscow(point):
    schedule = CollectionSchedule(point=point, kind='daily', daily_time='09:00')
    now = datetime(2026, 12, 5, 6, 0, tzinfo=ZoneInfo('UTC'))
    assert next_occurrence(schedule, now) == datetime(
        2026, 12, 6, 9, 0, tzinfo=ZoneInfo('Europe/Moscow')
    )


def test_history_context_cannot_be_reassigned(point, row):
    store(point, [row])
    point.address = 'Другой магазин'
    with pytest.raises(ValidationError):
        point.full_clean()


def test_confirmed_context_requires_city_and_address_marker():
    point = CollectionPoint(name='Точка', context_confirmed=True)
    with pytest.raises(ValidationError):
        point.full_clean()


def test_pandas_analytics_uses_observations_and_ignores_old_price(point, row):
    now = timezone.now()
    store(point, [row], now - timedelta(days=1))
    store(point, [{**row, 'price': Decimal('79.90'), 'unit_price': '79,90 ₽/шт'}], now)
    result = summarize(list(PriceObservation.objects.all()))
    assert result['minimum'] == 79.9 and result['maximum'] == 89.9
    assert result['mean'] == pytest.approx(84.9)
    assert result['change'] == pytest.approx(-10)
    assert result['change_percent'] == pytest.approx(-10 / 89.9 * 100)
    assert chart_png(PriceObservation.objects.all()).startswith(b'\x89PNG')


def test_analytics_orders_observations_with_same_timestamp_by_id(point, row):
    timestamp = timezone.now()
    store(point, [row], timestamp)
    store(point, [{**row, 'price': Decimal('79.90'), 'unit_price': '79,90 ₽/шт'}], timestamp)

    observations = list(PriceObservation.objects.all())
    result = summarize(observations)
    assert result['change'] == pytest.approx(-10)
    assert result['change_percent'] == pytest.approx(-10 / 89.9 * 100)
    assert result == summarize(reversed(observations))


def test_catalog_search_is_case_insensitive_in_russian_and_does_not_collect(
    reader, point, row, monkeypatch
):
    store(point, [row])
    collect = Mock()
    monkeypatch.setattr(scraping, 'collect', collect)
    response = reader.get(reverse('home'), {'point': point.pk, 'q': 'мОЛОКО'})
    assert response.status_code == 200
    assert len(response.context['products']) == 1
    assert '89,90' in response.content.decode()
    collect.assert_not_called()


def test_product_separates_points_packages_units_and_promo(reader, point, row):
    store(point, [row])
    store(point, [{**row, 'unit': 'кг', 'package': 'на вес', 'price': Decimal('500.00')}])
    store(point, [{**row, 'conditional': True, 'promotion': 'По карте', 'price': Decimal('50.00')}])
    other = CollectionPoint.objects.create(name='Другой магазин', transport='browser_api')
    store(other, [{**row, 'price': Decimal('1000.00')}])
    base = PriceObservation.objects.get(point=point, conditional=False, unit='шт')
    url = reverse('prices:product', args=[base.product_id])
    response = reader.get(url, {'point': point.pk, 'series': base.pk, 'period': 'all'})
    assert response.status_code == 200
    assert response.context['stats']['minimum'] == 89.9
    assert response.context['stats']['count'] == 1
    assert len(response.context['series_options']) == 3
    assert 'Недостаточно истории' in response.content.decode()
    assert reader.get(url, {'point': other.pk, 'series': base.pk}).status_code == 404


def test_product_defaults_to_point_with_its_history(reader, point, row):
    other = CollectionPoint.objects.create(name='Ярмарка', transport='browser_api')
    store(other, [row])
    product = Product.objects.get()
    url = reverse('prices:product', args=[product.pk])

    response = reader.get(url)
    assert response.status_code == 200
    assert response.context['point'] == other
    assert response.context['stats']['count'] == 1

    explicit = reader.get(url, {'point': point.pk})
    assert explicit.context['point'] == point
    assert explicit.context['stats']['count'] == 0


def test_product_old_series_link_shows_current_price(reader, point, row):
    now = timezone.now()
    store(point, [row], now - timedelta(days=2))
    original = PriceObservation.objects.get()
    store(point, [{**row, 'price': Decimal('79.90'), 'unit_price': '79,90 ₽/шт'}], now)
    store(point, [{**row, 'unit': 'кг', 'price': Decimal('99.90')}], now)
    url = reverse('prices:product', args=[original.product_id])

    response = reader.get(url, {'point': point.pk, 'series': original.pk})

    assert response.status_code == 200
    assert response.context['sample'].unit == original.unit
    assert response.context['sample'].price == Decimal('79.90')
    assert response.context['previous_change'] == Decimal('-10.00')
    assert response.context['stats']['count'] == 2


def test_product_period_links_keep_location_filters_without_history(reader, point, row):
    city = City.objects.create(name='Казань')
    store(point, [row])
    url = reverse('prices:product', args=[Product.objects.get().pk])
    response = reader.get(url, {'city': city.pk, 'fulfillment': 'delivery'})
    assert response.context['point'] is None

    links = BeautifulSoup(response.content, 'html.parser')
    period_href = links.select_one('.period-tabs a')['href']
    filtered = reader.get(f'{url}{period_href}')

    assert filtered.status_code == 200
    assert filtered.context['period'] == '7'
    assert filtered.context['city_id'] == city.pk
    assert filtered.context['fulfillment'] == 'delivery'
    assert filtered.context['point'] is None


def test_price_periods_include_today_and_filter_chart_table_and_stats_together(reader, point, row):
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    for days in (95, 89, 29, 6, 2, 0):
        store(point, [row], midnight - timedelta(days=days))
    store(point, [row], midnight - timedelta(days=6, seconds=1))
    url = reverse('prices:product', args=[Product.objects.get().pk])
    for period, count in [('7', 3), ('30', 5), ('90', 6), ('all', 7)]:
        response = reader.get(url, {'point': point.pk, 'period': period})
        context = response.context
        assert context['stats']['count'] == count
        assert 'Дней с замерами' not in response.content.decode()
        assert context['period_days'] == (96 if period == 'all' else int(period))
        assert context['period_end'] == midnight.date()
        assert len(context['chart_data']) == context['history'].paginator.count == count
        html = BeautifulSoup(response.content, 'html.parser')
        assert f'period={period}' in html.select_one('.period-tabs [aria-current]')['href']
        assert f'period={period}' in html.select_one('.price-chart')['src']
    assert reader.get(url, {'period': 'bad'}).status_code == 404


def test_short_history_preserves_each_selected_time_scale(reader, point, row):
    now = timezone.now()
    store(point, [row], now - timedelta(days=1))
    store(point, [row], now)
    chart = reverse('prices:chart', args=[Product.objects.get().pk])
    images = set()
    for period in ('7', '30', '90', 'all'):
        response = reader.get(chart, {'point': point.pk, 'period': period, 'scale': 'full'})
        assert response.status_code == 200 and response['Content-Type'] == 'image/png'
        images.add(response.content)
    assert len(images) == 4
    mobile = reader.get(chart, {'point': point.pk, 'period': '90', 'compact': '1'})
    assert mobile.status_code == 200 and mobile.content not in images


@pytest.mark.parametrize('compact', ['0', '1'])
def test_interactive_chart_returns_only_measured_prices(reader, point, row, compact):
    now = timezone.now().replace(microsecond=0)
    store(point, [row], now - timedelta(days=8))
    store(point, [row], now - timedelta(hours=2))
    store(point, [{**row, 'price': None, 'available': False}], now - timedelta(hours=1))
    store(point, [{**row, 'price': Decimal('85.07')}], now - timedelta(minutes=30))
    store(point, [{**row, 'price': Decimal('85.07'), 'unit_price': '85,07 ₽/шт'}], now)
    url = reverse('prices:chart', args=[Product.objects.get().pk])
    params = {'point': point.pk, 'period': '7', 'interactive': '1', 'compact': compact}
    chart = reader.get(url, params).json()
    assert chart['png'].startswith('iVBOR')
    first, last = chart['points']
    assert first['time'] == timezone.localtime(now - timedelta(hours=2)).strftime(
        '%d.%m.%Y, %H:%M:%S'
    )
    assert last['time'] == timezone.localtime(now).strftime('%d.%m.%Y, %H:%M:%S')
    assert [first['price'], last['price']] == ['89,90', '85,07']
    assert 0 < first['x'] < last['x'] <= 1
    assert 0 < first['y'] < last['y'] < 1
    full = reader.get(url, {**params, 'scale': 'full'}).json()['points']
    assert full[0]['x'] > first['x']


def test_chart_breaks_on_missing_prices_and_keeps_real_timestamps(point, row):
    now = timezone.now()
    store(point, [row], now - timedelta(days=5))
    store(point, [{**row, 'price': None, 'available': False}], now - timedelta(days=4))
    store(point, [row], now - timedelta(days=3))
    store(point, [row], now - timedelta(days=3, minutes=-10))
    store(point, [row], now)
    segments = price_segments(frame_for(PriceObservation.objects.all()))
    assert [len(segment) for segment in segments] == [1, 3]


def test_curve_goes_through_measured_prices_without_overshoot():
    prices = [189, 132.30, 199, 199, 139.30]
    curve = smooth_path([0, 1, 4, 6, 8], prices)
    segments = list(curve.iter_bezier())[1:]
    assert len(segments) == len(prices) - 1
    for (segment, _), start, end in zip(segments, prices, prices[1:]):
        ys = [segment(t / 100)[1] for t in range(101)]
        assert ys[0] == start and ys[-1] == end
        assert min(ys) >= min(start, end) - 1e-8
        assert max(ys) <= max(start, end) + 1e-8


def test_schedule_does_not_add_unobserved_prices(reader, point, row):
    CollectionSchedule.objects.create(point=point, interval_minutes=5)
    store(point, [row], timezone.now() - timedelta(days=4))
    store(point, [row])
    url = reverse('prices:product', args=[Product.objects.get().pk])
    response = reader.get(url, {'point': point.pk})
    assert response.context['history'].paginator.count == 2
    assert response.context['stats']['count'] == 2
    assert len(response.context['chart_data']) == 2
    assert 'Расчет между замерами' not in response.content.decode()
    assert PriceObservation.objects.count() == 2


def test_no_data_errors_and_unavailable_state(reader, point, row):
    empty = reader.get(reverse('home'))
    assert 'Пока нет наблюдений' in empty.content.decode()
    store(point, [{**row, 'price': None, 'available': False}])
    response = reader.get(reverse('home'), {'point': point.pk})
    assert 'Нет цены' in response.content.decode()
    for query in ({'point': 'bad'}, {'point': -1}, {'point': 999999}):
        assert reader.get(reverse('home'), query).status_code == 404


def test_store_comparison_uses_discounted_price_and_formats_group_offer(reader, point, row):
    store(point, [row])
    second = CollectionPoint.objects.create(
        name='Второй магазин',
        city=point.city,
        address='ул. Тестовая, 2',
        context_confirmed=True,
        fulfillment='retail',
    )
    promo = '{"n_plus_m":{"units_to_activate":2,"units_to_add":1}}'
    run = CollectionRun.objects.create(point=second, status='success')
    product = Product.objects.get()
    sample = PriceObservation.objects.create(
        run=run,
        product=product,
        point=second,
        unit=row['unit'],
        package=row['package'],
        price=Decimal('79.90'),
        old_price=Decimal('99.90'),
    )
    url = reverse('prices:product', args=[product.pk])
    result = reader.get(url, {'point': point.pk})
    block = BeautifulSoup(result.content, 'html.parser').select_one('.store-prices')
    assert block.select_one('strong').get_text().startswith('79,90 ₽')
    assert block.select_one('del').get_text() == '99,90 ₽'
    assert result.context['store_prices'][0].difference == Decimal('-10.00')
    sample.promotion = promo
    sample.old_price = None
    sample.save()
    result = reader.get(url, {'point': point.pk})
    assert 'Акция 2+1' in result.content.decode()
    assert 'n_plus_m' not in result.content.decode()
    assert result.context['store_prices'][0].difference == Decimal('-10.00')


@pytest.mark.parametrize('status', ['queued', 'running', 'partial', 'failed', 'success'])
def test_public_pages_show_measurements_without_collection_status(reader, point, row, status):
    previous = timezone.now() - timedelta(days=4)
    store(point, [row], previous)
    run = enqueue(point)
    run.status = status
    run.error = 'SOURCE_BLOCKED: HTTP 403'
    run.save()
    for url in [reverse('home'), reverse('prices:product', args=[Product.objects.get().pk])]:
        response = reader.get(url, {'point': point.pk})
        page = response.content.decode()
        assert 'last_run' not in response.context
        assert run.get_status_display() not in page
        assert run.error not in page
        assert 'Обновляем цены' not in page
        assert 'Не удалось обновить цены' not in page
        assert 'Предыдущие наблюдения сохранены' not in page
        assert timezone.localtime(previous).strftime('%d.%m, %H:%M') in page
        assert '89,90' in page
    assert PriceObservation.objects.count() == 1


def test_first_failure_does_not_claim_previous_prices_exist(reader, point):
    run = enqueue(point)
    run.status = 'failed'
    run.error = 'Internal diagnostic'
    run.save()
    page = reader.get(reverse('home'), {'point': point.pk}).content.decode()
    assert 'Пока нет наблюдений' in page
    assert 'Не удалось обновить цены' not in page
    assert 'Internal diagnostic' not in page
    assert 'Предыдущие наблюдения сохранены' not in page


def test_city_filter_has_no_cross_city_fallback(reader, point, row):
    store(point, [row])
    kazan = City.objects.create(name='Казань')
    response = reader.get(reverse('home'), {'city': kazan.pk})
    assert response.context['point'] is None
    assert len(response.context['products']) == 0
    assert reader.get(reverse('home'), {'city': kazan.pk, 'point': point.pk}).status_code == 404


def test_chart_endpoint_returns_png_without_collection(reader, point, row):
    store(point, [row])
    product = Product.objects.get()
    response = reader.get(reverse('prices:chart', args=[product.pk]), {'point': point.pk})
    assert response.status_code == 200 and response['Content-Type'] == 'image/png'


def test_product_keeps_chart_without_constant_price_message(reader, point, row):
    now = timezone.now()
    store(point, [row], now - timedelta(days=2))
    store(point, [row], now)
    url = reverse('prices:product', args=[Product.objects.get().pk])
    message = 'Во всех замерах за период цена одинакова.'

    constant = reader.get(url, {'point': point.pk})
    assert constant.status_code == 200
    assert message not in constant.content.decode()
    assert 'class="price-chart"' in constant.content.decode()

    cheaper = {**row, 'price': Decimal('79.90'), 'unit_price': '79,90 ₽/шт'}
    store(point, [cheaper], now - timedelta(days=1))
    varying = reader.get(url, {'point': point.pk})
    assert varying.context['stats']['change'] == 0
    assert message not in varying.content.decode()


def test_admin_manual_queue_is_post_only_and_requires_both_permissions(client, point):
    user = get_user_model().objects.create_user(username='manager', is_staff=True)
    client.force_login(user)
    url = reverse('admin:prices_collectionpoint_collect', args=[point.pk])
    assert client.get(url).status_code == 405
    assert client.post(url).status_code == 403
    user.user_permissions.add(Permission.objects.get(codename='change_collectionpoint'))
    assert client.post(url).status_code == 403
    user.user_permissions.add(Permission.objects.get(codename='add_collectionrun'))
    assert client.post(url).status_code == 302
    assert client.post(url).status_code == 302
    assert CollectionRun.objects.filter(point=point).count() == 1
    assert CollectionRun.objects.get().requested_by == user


def test_admin_manual_queue_csrf(point):
    user = get_user_model().objects.create_user(username='root', is_staff=True, is_superuser=True)
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    url = reverse('admin:prices_collectionpoint_collect', args=[point.pk])
    assert client.post(url).status_code == 403
    page = client.get(reverse('admin:prices_collectionpoint_change', args=[point.pk]))
    assert page.status_code == 200
    response = client.post(url, {'csrfmiddlewaretoken': page.cookies['csrftoken'].value})
    assert response.status_code == 302


def test_admin_journal_is_read_only(client, point):
    run = enqueue(point)
    user = get_user_model().objects.create_user(username='root', is_staff=True, is_superuser=True)
    client.force_login(user)
    url = reverse('admin:prices_collectionrun_change', args=[run.pk])
    assert client.get(url).status_code == 200
    assert client.post(url, {'status': 'success'}).status_code == 403
    run.refresh_from_db()
    assert run.status == 'queued'


@pytest.mark.parametrize('transport', ['http', 'selenium'])
def test_obsolete_sources_cannot_launch_collection(transport, monkeypatch):
    point = CollectionPoint.objects.create(name='Архив', transport=transport)
    browser = Mock()
    monkeypatch.setattr(scraping, 'browser_collect', browser)
    with pytest.raises(ValueError, match='справочника'):
        enqueue(point)
    with pytest.raises(ValueError, match='справочника'):
        scraping.collect(point)
    browser.assert_not_called()
    assert not CollectionRun.objects.exists()


def test_context_change_during_network_request_discards_result(point, row, monkeypatch):
    def collect(current):
        CollectionPoint.objects.filter(pk=current.pk).update(address='Новый адрес')
        return [row], {}

    monkeypatch.setattr(scraping, 'collect', collect)
    run = enqueue(point)
    process_run(run)
    run.refresh_from_db()
    assert run.status == 'failed'
    assert 'во время сбора' in run.error
    assert not PriceObservation.objects.exists()


def test_archived_observations_are_read_only(reader, row):
    point = CollectionPoint.objects.create(name=CollectionPoint.IMPORT_NAME)
    run = CollectionRun.objects.create(point=point, trigger='import')
    save_rows(run, [row], timezone.now(), 'file_mtime')
    assert point not in reader.get(reverse('home')).context['points']
    url = reverse('prices:product', args=[Product.objects.get().pk])
    assert reader.get(url, {'point': point.pk, 'period': 'all'}).context['stats']['minimum'] == 89.9
    point.transport = 'browser_api'
    with pytest.raises(ValueError, match='архивных данных'):
        enqueue(point)


def test_catalog_ranks_changes_in_current_series_before_pagination(reader, point, row):
    now = timezone.now()
    fixed = [{**row, 'source_id': str(n), 'name': f'А товар {n}'} for n in range(24)]
    changing = {**row, 'name': 'Я товар', 'unit_price': ''}
    store(point, fixed, now - timedelta(days=2))
    for value in [90, 100, 90]:
        store(point, [{**changing, 'price': Decimal(value)}], now)
    response = reader.get(reverse('home'), {'point': point.pk})
    first = response.context['products'][0]
    assert (first.name, first.changes, first.measurements) == ('Я товар', 2, 3)
    assert response.context['page'].paginator.count == 25
    assert reader.get(reverse('home'), {'q': 'товар'}).context['products'][0] == first
    store(point, [{**changing, 'package': '2 л'}], now)
    page = reader.get(reverse('home'), {'point': point.pk, 'q': 'Я товар'})
    current = page.context['products'][0]
    assert (current.changes, current.measurements) == (0, 1)


def test_catalog_limits_history_and_ignores_invalid_prices(reader, point, row):
    now = timezone.now()
    for days, price, unit_price in [
        (40, 10, ''),
        (5, 20, ''),
        (4, 20, ''),
        (3, 70, '20 ₽/шт'),
        (2, 25, ''),
        (1, 35, ''),
    ]:
        store(
            point,
            [{**row, 'price': Decimal(price), 'unit_price': unit_price}],
            now - timedelta(days=days),
        )
    item = reader.get(reverse('home')).context['products'][0]
    assert (item.changes, item.measurements) == (1, 4)


def test_catalog_default_and_switching_city(reader, point, row):
    other = CollectionPoint.objects.create(
        name='Ближний',
        city=City.objects.create(name='Казань'),
        context_confirmed=True,
        transport='browser_api',
        fulfillment='retail',
    )
    store(other, [row])
    store(point, [row])
    store(point, [row])
    assert reader.get(reverse('home')).context['point'] == point
    response = reader.get(reverse('home'), {'city': other.city_id, 'point': other.pk})
    assert response.context['point'] == other
    html = BeautifulSoup(response.content, 'html.parser')
    assert {int(o['value']) for o in html.select('#point option[data-city]')} == {
        point.pk,
        other.pk,
    }
    assert {int(o['value']) for o in html.select('#city option') if o['value']} == {
        point.city_id,
        other.city_id,
    }


def test_product_latest_and_catalog_pagination(reader, point, row):
    rows = [{**row, 'source_id': str(number), 'name': f'Товар {number:03}'} for number in range(25)]
    store(point, rows)
    store(point, [{**rows[0], 'price': Decimal('75.00')}])
    response = reader.get(reverse('home'), {'point': point.pk})
    assert response.context['page'].paginator.count == 25
    assert len(response.context['products']) == 20
    assert response.context['products'][0].latest.price == Decimal('75.00')
    second = reader.get(reverse('home'), {'point': point.pk, 'page': 2})
    assert len(second.context['products']) == 5


def test_temporary_schedule_stops_automatically_at_deadline(point, monkeypatch):
    now = timezone.now()
    schedule = CollectionSchedule.objects.create(
        point=point,
        enabled=True,
        interval_minutes=5,
        ends_at=now,
        next_run_at=now - timedelta(minutes=5),
    )
    run = enqueue(point, CollectionRun.Trigger.SCHEDULE)
    enqueue_due(now)
    schedule.refresh_from_db()
    assert not schedule.enabled and schedule.next_run_at is None
    collect = Mock()
    monkeypatch.setattr(scraping, 'collect', collect)
    process_run(run)
    run.refresh_from_db()
    assert run.status == 'failed' and 'истек' in run.error
    collect.assert_not_called()


def test_temporary_schedule_runs_before_deadline(point):
    now = timezone.now()
    schedule = CollectionSchedule.objects.create(
        point=point,
        enabled=True,
        interval_minutes=5,
        ends_at=now + timedelta(days=3),
        next_run_at=now,
    )
    enqueue_due(now)
    schedule.refresh_from_db()
    assert schedule.enabled
    assert schedule.next_run_at == now + timedelta(minutes=5)
    assert CollectionRun.objects.get().trigger == 'schedule'


def test_schedule_screen_matches_mockup_and_saves_minutes(client, point):
    schedule = CollectionSchedule.objects.create(point=point, interval_minutes=360)
    user = get_user_model().objects.create_user(username='root', is_staff=True, is_superuser=True)
    client.force_login(user)
    url = reverse('admin:prices_collectionschedule_change', args=[schedule.pk])
    page = client.get(url)
    assert page.status_code == 200
    html = page.content.decode()
    for label in (
        'Расписание сбора',
        'Настройки',
        'Состояние',
        'Журнал запусков',
        'Отключить после',
    ):
        assert label in html
    response = client.post(
        url,
        {
            'point': point.pk,
            'kind': 'interval',
            'interval': '5',
            'interval_unit': 'minutes',
            'daily_time': '09:00',
            'enabled': 'on',
            'ends_at': '2026-12-08T20:32',
            '_continue': '1',
        },
    )
    assert response.status_code == 302, (
        response.context['adminform'].form.errors
        if response.status_code == 200
        else response.content
    )
    schedule.refresh_from_db()
    assert schedule.interval_minutes == 5
    assert schedule.enabled and schedule.ends_at is not None
    assert client.get(reverse('admin:index')).url == url


def test_catalog_change_is_from_previous_observation_of_same_series(reader, point, row):
    store(point, [row], timezone.now() - timedelta(hours=1))
    store(point, [{**row, 'price': Decimal('79.90'), 'unit_price': '79,90 ₽/шт'}])
    response = reader.get(reverse('home'), {'point': point.pk})
    assert response.context['products'][0].change == Decimal('-10.00')


def test_catalog_category_follows_store_search_page_and_product(reader, point, row):
    milk = [{**row, 'source_id': str(9000 + i), 'category': 'Молочное / Молоко'} for i in range(22)]
    store(
        point,
        [
            *milk,
            {**row, 'source_id': '50', 'name': 'Кефир', 'category': 'Молочное / Кефир'},
            {**row, 'source_id': '51', 'category': 'Бакалея'},
        ],
    )
    store(
        CollectionPoint.objects.create(name='Другая точка', transport='browser_api'),
        [{**row, 'source_id': '52', 'category': 'Хлеб'}],
    )
    response = reader.get(
        reverse('home'), {'category': 'Молочное', 'point': point.pk, 'q': 'молоко'}
    )
    assert response.context['categories'] == [('Бакалея', 1), ('Молочное', 23)]
    assert response.context['page'].paginator.count == 22
    page = BeautifulSoup(response.content, 'html.parser')
    assert page.select_one('#category option[selected]')['value'] == 'Молочное'
    assert page.select_one('.catalog-toolbar input[name=category]')['value'] == 'Молочное'
    page2 = reader.get(
        reverse('home') + page.select_one('a[aria-label="Следующая страница"]')['href']
    )
    assert len(page2.context['products']) == 2
    link = BeautifulSoup(page2.content, 'html.parser').select_one('.product-name')['href']
    detail = BeautifulSoup(reader.get(link).content, 'html.parser')
    back = reader.get(detail.select_one('.back-link')['href'])
    assert back.context['page'].number == 2
    assert back.context['query'] == 'молоко'
    assert back.context['category'] == 'Молочное'
    assert len(back.context['products']) == 2
