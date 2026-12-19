import copy
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from prices.models import (
    City,
    CollectionPoint,
    CollectionRun,
    CollectionSchedule,
    PriceObservation,
    Shop,
)
from prices.parser_api import normalize_result
from prices.services import enqueue, tick

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def chrome_ready(monkeypatch):
    monkeypatch.setattr('prices.worker_http.exchange.ready', lambda: True)


@pytest.fixture
def point():
    return CollectionPoint.objects.create(
        name='ТЦ Сувар Плаза',
        city=City.objects.create(name='Казань'),
        address='г Казань, ул Спартаковская, д 6',
        context_marker='Спартаковская',
        fulfillment='retail',
        context_confirmed=True,
        source_store_id='2285',
        category_url='https://www.perekrestok.ru/shops/shop/51',
        transport='browser_api',
    )


@pytest.fixture
def payload():
    address = 'Татарстан Респ, Казань г, Спартаковская ул, Дом 6'
    row = {
        'store_id': '2285',
        'plu': '123',
        'name': 'Молоко 1л',
        'price': 149.99,
        'price_regular': 199.99,
        'price_discount': 149.99,
        'price_cart_condition': 69.99,
        'category_top': 'Молоко, сыр, яйца',
        'category': 'Молоко',
        'uom': 'PCE',
        'package': '1 л',
        'is_available': 1,
        'photo_url': 'https://tsx.x5static.net/i/photo.webp',
        'product_url': 'https://www.perekrestok.ru/product/p--123',
    }
    return {
        'rows': [row],
        'meta': {
            'city': 'Казань',
            'storeId': '2285',
            'address': address,
            'params': {'mode': 'store'},
            'products_total': 1,
            'failed': [],
            'truncated': [],
            'perCategory': [{'id': 'c1'}],
        },
    }


def test_api_keeps_base_price_and_cart_condition_separate(point, payload):
    rows, context = normalize_result(point, payload)
    assert rows[0]['price'] == Decimal('149.99')
    assert rows[0]['old_price'] == Decimal('199.99')
    assert rows[0]['conditional'] is False
    assert rows[0]['unit'] == 'шт'
    assert rows[0]['source_details'] == {'cart_condition_price': '69.99'}
    assert context['store_id'] == '2285' and context['evidence'] == 'store_catalog_api'


@pytest.mark.parametrize(
    'bad',
    [
        'store',
        'city',
        'address',
        'mixed_store',
        'mixed_city',
        'mixed_address',
        'mode',
        'cart_as_base',
        'plu',
        'count',
    ],
)
def test_invalid_api_context_and_prices_never_enter_database(point, payload, bad):
    data = copy.deepcopy(payload)
    if bad == 'store':
        data['meta']['storeId'] = '51'
    if bad == 'city':
        data['meta']['city'] = 'Москва'
    if bad == 'address':
        data['meta']['address'] = 'Казань, ул Другая, д 6'
    if bad == 'mixed_store':
        data['rows'][0]['store_id'] = '999'
    if bad == 'mixed_city':
        data['rows'][0]['city'] = 'Москва'
    if bad == 'mixed_address':
        data['rows'][0]['store_address'] = 'Казань, ул Другая, д 6'
    if bad == 'mode':
        data['meta']['params']['mode'] = 'delivery'
    if bad == 'cart_as_base':
        data['rows'][0]['price'] = 69.99
    if bad == 'plu':
        data['rows'][0]['plu'] = '999'
    if bad == 'count':
        data['meta']['products_total'] = 2
    with pytest.raises(ValueError):
        normalize_result(point, data)
    assert not PriceObservation.objects.exists()


def test_schedule_and_manual_request_reach_history(point, payload, monkeypatch):
    monkeypatch.setattr('prices.scraping.browser_collect', lambda point: payload)
    CollectionSchedule.objects.create(
        point=point,
        enabled=True,
        interval_minutes=5,
        next_run_at=timezone.now(),
        ends_at=timezone.now() + timedelta(days=1),
    )
    tick()
    assert CollectionRun.objects.get().status == 'success'
    enqueue(point)
    tick()
    tick()
    assert PriceObservation.objects.count() == 2
    item = PriceObservation.objects.first()
    assert item.run.context_snapshot['observed']['store_id'] == '2285'
    assert item.source_details['cart_condition_price'] == '69.99'
    assert item.product.image_source == payload['rows'][0]['photo_url']


def test_api_transport_requires_real_sap_code(point):
    from django.core.exceptions import ValidationError

    point.source_store_id = 'XSEO'
    with pytest.raises(ValidationError):
        point.full_clean()


def test_disabled_schedule_does_not_block_manual_run(point, payload, monkeypatch):
    schedule = CollectionSchedule.objects.create(
        point=point, enabled=True, next_run_at=timezone.now()
    )

    def capture(point):
        CollectionSchedule.objects.filter(pk=schedule.pk).update(enabled=False)
        return payload

    monkeypatch.setattr('prices.scraping.browser_collect', capture)
    tick()
    assert CollectionRun.objects.get().status == 'failed'
    assert not PriceObservation.objects.exists()
    enqueue(point)
    tick()
    assert PriceObservation.objects.count() == 1


@pytest.mark.parametrize('scheduled', [False, True])
def test_queue_waits_for_windows_worker(point, payload, monkeypatch, scheduled):
    from unittest.mock import Mock

    collect = Mock(return_value=payload)
    monkeypatch.setattr('prices.worker_http.exchange.collect', collect)
    monkeypatch.setattr('prices.worker_http.exchange.ready', lambda: False)
    if scheduled:
        CollectionSchedule.objects.create(point=point, enabled=True, next_run_at=timezone.now())
    else:
        enqueue(point)
    tick()
    run = CollectionRun.objects.get()
    assert run.status == 'queued' and run.started_at is None
    collect.assert_not_called()
    monkeypatch.setattr('prices.worker_http.exchange.ready', lambda: True)
    tick()
    tick()
    run.refresh_from_db()
    assert run.status == 'success' and PriceObservation.objects.count() == 1
    collect.assert_called_once()


@pytest.mark.parametrize('blocked_api', [False, True])
def test_windows_chrome_checks_api_even_if_page_is_blocked(
    point, payload, monkeypatch, blocked_api
):
    from contextlib import ExitStack
    from unittest.mock import MagicMock

    from prices.chrome import browser_session, capture

    driver = MagicMock(current_url=point.category_url, page_source='<h1>403</h1>')
    driver.__enter__.return_value = driver
    coords = [55.78, 49.13]
    Shop.objects.create(
        page_id=51,
        city='Казань',
        address=point.address,
        name=point.name,
        coordinates=coords,
        synced_at=timezone.now(),
    )
    store = {'storeId': '2285', 'address': payload['meta']['address']}
    response = {'error': 'HTTP 403'} if blocked_api else {'result': payload}
    driver.execute_script.side_effect = [None, None, {'result': store}, None, response]
    monkeypatch.setattr('selenium.webdriver.Chrome', lambda **kwargs: driver)

    def desktop(url, params):
        with ExitStack() as stack:
            browser = browser_session(stack, None)
            return capture(browser, {'url': url, 'params': params})

    monkeypatch.setattr('prices.worker_http.exchange.collect', desktop)
    run = enqueue(point)
    tick()
    run.refresh_from_db()
    driver.get.assert_called_once_with(point.category_url)
    assert driver.execute_script.call_args_list[1].args[1:] == ('resolveStore', coords)
    options = driver.execute_script.call_args_list[3].args[2]
    assert 'maxProducts' not in options and 'maxCategories' not in options
    assert options['store']['storeId'] == '2285' and options['city'] == 'Казань'
    assert 'top' not in options
    driver.__exit__.assert_called_once()
    if blocked_api:
        assert run.status == 'failed' and '403' in run.error
        assert not PriceObservation.objects.exists()
    else:
        assert run.status == 'success'
        assert PriceObservation.objects.get().price == Decimal('149.99')


def test_first_collection_resolves_store_by_address(point, payload, monkeypatch):
    point.source_store_id = ''
    point.save()
    monkeypatch.setattr('prices.scraping.browser_collect', lambda point: payload)
    enqueue(point)
    tick()
    point.refresh_from_db()
    assert point.source_store_id == '2285'
    assert PriceObservation.objects.count() == 1


def test_store_address_with_optional_postcode(point, payload):
    point.source_store_id = ''
    point.city.name = payload['meta']['city'] = 'Сочи'
    point.address = '354200, Краснодарский край, Сочи г, Победы ул, Лазаревский р-н, Дом 1А'
    address = 'Краснодарский край, Сочи г, Победы ул, Лазаревский внутригородской р-н, Дом 1А'
    payload['meta']['address'] = address
    assert normalize_result(point, payload)[0]
    point.address = point.address.removeprefix('354200, ')
    payload['meta']['address'] = '354200, ' + address
    assert normalize_result(point, payload)[0]
    payload['meta']['address'] = address.replace('1А', '1Б')
    with pytest.raises(ValueError, match='Адрес'):
        normalize_result(point, payload)


def test_wrong_building_never_binds_store(point, payload):
    point.source_store_id = ''
    payload['meta']['address'] += ', корпус 2'
    with pytest.raises(ValueError, match='Адрес'):
        normalize_result(point, payload)


@pytest.mark.parametrize(
    'address, expected',
    [
        ('Москва г, Краснодарская ул, Дом 51, Корпус 2', True),
        ('Москва, ул Краснодарская, д.51к2', True),
        ('Москва, Краснодарская улица, д 2, корпус 51', False),
        ('Москва, Краснодарская улица, д 51, строение 2', False),
        ('Москва, Краснодарская улица, д 51', False),
        ('Москва, Краснодарский проезд, д 51, корпус 2', False),
        ('Москва, Краснодарская площадь, д 51, корпус 2', False),
        ('Казань, Краснодарская улица, д 51, корпус 2', False),
        (None, False),
    ],
)
def test_store_address_preserves_house_and_block(address, expected):
    from prices.parser_api import matches_store

    assert matches_store('Москва', 'улица Краснодарская, 51, корпус 2', address) is expected


def test_shorter_street_name_does_not_match_another_street():
    from prices.parser_api import matches_store

    assert not matches_store('Москва', 'Садовая ул, 5', 'Москва, Большая Садовая ул, д 5')


def test_reject_neighbour_before_loading_categories():
    from unittest.mock import Mock

    from prices.scraping import run_parser

    driver = Mock()
    driver.execute_script.side_effect = [
        None,
        None,
        {'result': {'storeId': '2151', 'address': 'Москва г, Саянская ул, Дом 8А'}},
    ]
    with pytest.raises(ValueError, match='Адрес'):
        run_parser(
            driver,
            {
                'city': 'Москва',
                'address': 'Москва, ул. Магнитогорская, дом 2',
                'storeId': '',
                'coordinates': [55.77, 37.82],
            },
        )
    assert driver.execute_script.call_count == 3


def test_binding_checks_directory_before_saving(point, payload, monkeypatch):
    point.source_store_id = ''
    point.save()
    monkeypatch.setattr('prices.scraping.browser_collect', lambda p: payload)
    shop = Shop.objects.create(
        page_id=51, city='Казань', address=point.address, name='ТЦ', synced_at=timezone.now()
    )
    duplicate = Shop.objects.create(
        page_id=52, city=shop.city, address=shop.address, name='ТЦ 2', synced_at=timezone.now()
    )
    run = enqueue(point)
    tick()
    run.refresh_from_db()
    assert run.status == 'failed' and not PriceObservation.objects.exists()
    duplicate.delete()
    enqueue(point)
    tick()
    shop.refresh_from_db()
    point.refresh_from_db()
    assert shop.store_id == point.source_store_id == '2285'
    assert PriceObservation.objects.count() == 1


def test_store_prices(reader, point, payload, monkeypatch):
    from django.urls import reverse

    monkeypatch.setattr('prices.scraping.browser_collect', lambda p: payload)
    enqueue(point)
    tick()
    sample = PriceObservation.objects.get()
    url = reverse('prices:product', args=[sample.product_id])
    filters = {'city': point.city_id, 'point': point.pk}
    for city, price in [('Москва', 130), ('Казань', 160)]:
        shop = CollectionPoint.objects.create(
            name=city,
            address='Адрес ' + city,
            city=City.objects.get_or_create(name=city)[0],
            context_confirmed=True,
            fulfillment='retail',
        )
        for value in (90, price):
            run = CollectionRun.objects.create(point=shop, status='partial')
            item = PriceObservation.objects.create(
                point=shop,
                product=sample.product,
                run=run,
                price=value,
                unit=sample.unit,
                package=sample.package,
            )
    response = reader.get(url, filters)
    rows = response.context['store_prices']
    assert [row.difference for row in rows] == [Decimal('10.01'), Decimal('-19.99')]
    assert 'Адрес Москва' in response.content.decode()
    item.available = False
    item.save()
    assert reader.get(url, filters).context['store_prices'][0].difference is None
    item.package = '2 л'
    item.save()
    assert len(reader.get(url, filters).context['store_prices']) == 1
    sample.price = None
    sample.save()
    assert not reader.get(url, filters).context['store_prices']


def test_browser_session_reuses_minimized_window_and_reopens_after_close(monkeypatch):
    from contextlib import ExitStack
    from unittest.mock import MagicMock

    from prices.chrome import browser_session

    first, second = MagicMock(), MagicMock()
    for driver in [first, second]:
        driver.__enter__.return_value = driver
    browsers = iter([first, second])
    monkeypatch.setattr('prices.chrome.open_browser', lambda: next(browsers))
    with ExitStack() as stack:
        driver = browser_session(stack, None)
        assert browser_session(stack, driver) is first
        first.minimize_window.assert_called_once()
        first.__exit__.assert_not_called()
        driver.window_handles = []
        assert browser_session(stack, driver) is second
        first.__exit__.assert_called_once()
        second.minimize_window.assert_called_once()
    second.__exit__.assert_called_once()
