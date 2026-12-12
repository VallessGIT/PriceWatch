from email.utils import formatdate
from unittest.mock import Mock, call

import pytest

from prices import shop_map


def test_directory_retries_after_limit(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(shop_map.time, 'sleep', sleep)
    now = shop_map.time.time()
    deadline = shop_map.time.monotonic() + 1800
    fetch = Mock(
        side_effect=[
            shop_map.RateLimited('17'),
            shop_map.RateLimited(formatdate(now + 40, usegmt=True)),
            shop_map.RateLimited(None),
            'ok',
        ]
    )
    assert shop_map.retry(fetch, deadline) == 'ok'
    assert sleep.call_args_list == [call(17), call(pytest.approx(40, abs=1.5)), call(240)]


def test_directory_stops_after_three_retries(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(shop_map.time, 'sleep', sleep)
    deadline = shop_map.time.monotonic() + 1800
    fetch = Mock(side_effect=shop_map.RateLimited('invalid'))
    with pytest.raises(ValueError, match='429'):
        shop_map.retry(fetch, deadline)
    assert fetch.call_count == 4
    assert sleep.call_args_list == [call(60), call(120), call(240)]
    with pytest.raises(ValueError, match='429'):
        shop_map.retry(Mock(side_effect=shop_map.RateLimited('3600')), deadline)
    assert sleep.call_count == 3


def test_map_covers_all_ids_and_retries_only_missing_card(monkeypatch):
    monkeypatch.setattr(shop_map.time, 'sleep', lambda delay: None)
    monkeypatch.setattr(
        shop_map,
        'response',
        lambda *_: {
            'items': [
                {'id': 51, 'isCatalogAvailable': True},
                {'id': 456, 'isCatalogAvailable': True},
                {'id': 57, 'isCatalogAvailable': False},
            ]
        },
    )
    shop = {
        'id': 51,
        'city': {'name': 'Казань'},
        'title': 'ТЦ',
        'address': 'Спартаковская, 6',
        'location': {'coordinates': [49.13, 55.78]},
        'isCatalogAvailable': True,
    }
    monkeypatch.setattr(shop_map, 'city_pages', lambda driver: [[shop]])
    card = Mock(
        side_effect=[shop_map.RateLimited('2'), dict(shop, id=456, city={'name': 'Ижевск'})]
    )
    monkeypatch.setattr(shop_map, 'card', card)
    driver = Mock()
    result = shop_map.collect_shops(driver)
    assert result['total'] == 2
    assert {r['city'] for r in result['rows']} == {'Ижевск', 'Казань'}
    assert result['rows'][0]['coordinates'] == [55.78, 49.13]
    assert card.call_args_list == [call(driver, 456), call(driver, 456)]
