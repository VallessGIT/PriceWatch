from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from prices.analytics import summarize
from prices.models import City, CollectionPoint, CollectionSchedule, DirectorySync, Product, Shop
from prices.scraping import normalize_row
from prices.services import enqueue, save_rows, tick

pytestmark = pytest.mark.django_db


@pytest.fixture
def operator(client):
    user = get_user_model().objects.create(username='operator', is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


def test_custom_lists_forms_history_and_auth_routes(client, operator):
    city = City.objects.create(name='Казань')
    point = CollectionPoint.objects.create(name='Магазин', city=city, transport='browser_api')
    schedule = CollectionSchedule.objects.create(point=point)
    product = Product.objects.create(
        source_id='123', name='Молоко', url='https://www.perekrestok.ru/product/p--123'
    )
    run = enqueue(point)
    group = Group.objects.create(name='Оператор')
    objects = [city, point, schedule, product, run, group, operator]
    for obj in objects:
        opts = obj._meta
        prefix = f'admin:{opts.app_label}_{opts.model_name}'
        for suffix, args in [('changelist', []), ('change', [obj.pk]), ('history', [obj.pk])]:
            response = client.get(reverse(f'{prefix}_{suffix}', args=args))
            assert response.status_code == 200, (prefix, suffix)
            html = response.content.decode()
            assert 'management-sidebar' in html
            assert '/static/admin/css/' not in html
            assert 'id="content-main"' not in html
    for name in [
        'prices_city',
        'prices_collectionpoint',
        'prices_collectionschedule',
        'auth_user',
        'auth_group',
    ]:
        response = client.get(reverse(f'admin:{name}_add'))
        assert response.status_code == 200
        assert 'management-' in response.content.decode()
    assert (
        client.get(reverse('admin:auth_user_password_change', args=[operator.pk])).status_code
        == 200
    )
    assert client.get(reverse('admin:password_change')).status_code == 200
    assert client.get(reverse('admin:prices_city_delete', args=[city.pk])).status_code == 200


def test_custom_form_saves_validates_and_filters(client, operator):
    response = client.post(reverse('admin:prices_city_add'), {'name': 'Москва', '_save': ''})
    assert response.status_code == 302
    city = City.objects.get(name='Москва')
    response = client.post(
        reverse('admin:prices_city_change', args=[city.pk]), {'name': '', '_save': ''}
    )
    assert response.status_code == 200
    assert response.context['adminform'].form.errors['name']
    for i in range(30):
        City.objects.create(name=f'Город {i:02}')
    response = client.get(reverse('admin:prices_city_changelist'), {'p': 2})
    assert len(response.context['management_rows']) == 6
    response = client.get(reverse('admin:prices_city_changelist'), {'q': 'Москва'})
    assert len(response.context['management_rows']) == 1
    assert 'Москва' in response.content.decode()


def test_history_keeps_navigation_to_older_changes(client, operator):
    city = City.objects.create(name='Казань')
    content_type = ContentType.objects.get_for_model(city)
    LogEntry.objects.bulk_create(
        [
            LogEntry(
                user=operator,
                content_type=content_type,
                object_id=str(city.pk),
                object_repr=str(city),
                action_flag=CHANGE,
                change_message=f'Изменение {i}',
            )
            for i in range(101)
        ]
    )
    url = reverse('admin:prices_city_history', args=[city.pk])
    response = client.get(url)
    assert '?p=2' in response.content.decode()
    response = client.get(url, {'p': 2})
    assert len(response.context['action_list']) == 1
    assert '?p=1' in response.content.decode()


def test_saving_schedule_preserves_deadline_seconds(client, operator):
    point = CollectionPoint.objects.create(name='Магазин', transport='browser_api')
    deadline = timezone.now().replace(microsecond=403603, second=47) + timedelta(days=2)
    schedule = CollectionSchedule.objects.create(point=point, ends_at=deadline)
    url = reverse('admin:prices_collectionschedule_change', args=[schedule.pk])
    response = client.get(url)
    field = response.context['adminform'].form['ends_at']
    value = field.field.widget.format_value(field.value())
    response = client.post(
        url,
        {
            'point': point.pk,
            'kind': 'interval',
            'interval': '5',
            'interval_unit': 'minutes',
            'daily_time': '09:00',
            'ends_at': value,
            '_save': '',
        },
    )
    assert response.status_code == 302
    schedule.refresh_from_db()
    assert schedule.ends_at == deadline


@pytest.mark.parametrize('transport', ['http', 'selenium'])
def test_archive_has_no_collection_controls(client, operator, transport):
    point = CollectionPoint.objects.create(name='Архив', transport=transport)
    response = client.get(reverse('admin:prices_collectionpoint_change', args=[point.pk]))
    assert not response.context['can_collect']
    client.post(reverse('admin:prices_collectionpoint_collect', args=[point.pk]))
    assert not point.runs.exists()


def test_demo_point_has_no_collection_controls(client, operator):
    demo = CollectionPoint.objects.create(name='Демо', is_demo=True)
    response = client.get(reverse('admin:prices_collectionpoint_change', args=[demo.pk]))
    assert not response.context['can_collect']
    response = client.get(reverse('admin:prices_collectionschedule_add'))
    assert 'Демо' not in response.content.decode()


def test_new_ui_obeys_permissions_and_hides_mutations(client):
    staff = get_user_model().objects.create(username='viewer', is_staff=True)
    client.force_login(staff)
    url = reverse('admin:prices_city_changelist')
    assert client.get(url).status_code == 403
    staff.user_permissions.add(Permission.objects.get(codename='view_city'))
    city = City.objects.create(name='Казань')
    response = client.get(reverse('admin:prices_city_change', args=[city.pk]))
    assert response.status_code == 200
    assert 'name="_save"' not in response.content.decode()
    assert 'Удалить</a>' not in response.content.decode()
    assert (
        client.post(
            reverse('admin:prices_city_change', args=[city.pk]), {'name': 'Другой'}
        ).status_code
        == 403
    )
    assert client.get(reverse('admin:auth_user_changelist')).status_code == 403


def test_published_price_survives_out_of_stock_in_catalog_history_and_chart(reader):
    point = CollectionPoint.objects.create(name='Магазин', transport='browser_api')
    row = normalize_row(
        {'name': 'Молоко', 'url': 'https://www.perekrestok.ru/product/p--123', 'price': '89.90'}
    )
    row['available'] = False
    save_rows(enqueue(point), [row], timezone.now())
    product = Product.objects.get()
    for url in [reverse('home'), reverse('prices:product', args=[product.pk])]:
        response = reader.get(url, {'point': point.pk})
        assert '89,90' in response.content.decode()
        assert 'Нет в наличии' in response.content.decode()
        assert 'Нет цены' not in response.content.decode()
    assert summarize(list(point.observations.all()))['count'] == 1
    assert point.observations.get().available is False


@pytest.fixture
def stores(db):
    now = timezone.now()
    Shop.objects.create(
        page_id=51,
        city='Казань',
        address='улица Спартаковская, 6',
        name='Магазин',
        store_id='2285',
        synced_at=now,
    )
    Shop.objects.create(
        page_id=57,
        city='Казань',
        address='проспект Ямашева, 93',
        name='Рынок',
        synced_at=now,
    )


def test_choose_store_by_address_and_open_schedule(client, operator, stores):
    url = reverse('admin:prices_collectionpoint_add')
    html = client.get(url).content.decode()
    assert 'Спартаковская, 6' in html and 'Ямашева, 93' in html
    for key in (
        'source_store_id',
        'category_url',
        'product_limit',
        'transport',
        'context_marker',
        'full_catalog',
    ):
        assert f'name="{key}"' not in html
    invalid = client.post(url, {'store': '99999'})
    assert invalid.context['adminform'].form.errors['store']
    assert not CollectionPoint.objects.exists()
    response = client.post(url, {'store': '51', 'source_store_id': '123'})
    point = CollectionPoint.objects.get()
    assert point.source_store_id == '2285'
    assert point.city.name == 'Казань' and point.category_url.endswith('/51')
    assert point.enabled and point.transport == 'browser_api'
    assert response.url == reverse('admin:prices_collectionschedule_add') + '?store=51'
    page = client.get(response.url)
    assert 'Казань, улица Спартаковская, 6' in page.content.decode()
    assert int(page.context['adminform'].form['store'].value()) == 51
    second = client.post(url, {'store': '51'})
    assert second.url == reverse('admin:prices_collectionpoint_change', args=[point.pk])
    assert CollectionPoint.objects.count() == 1


def test_store_without_catalog_code_is_selected_by_address(client, operator, stores):
    response = client.post(reverse('admin:prices_collectionpoint_add'), {'store': '57'})
    assert response.status_code == 302
    point = CollectionPoint.objects.get()
    assert point.address == 'проспект Ямашева, 93'
    assert point.source_store_id == ''
    point.full_clean()


@pytest.fixture
def directory_data():
    return {
        'total': 2,
        'rows': [
            dict(
                page_id=354,
                city='Москва',
                address='ул. Примерная, 1',
                name='ТЦ',
                coordinates=[55.7, 37.6],
            ),
            dict(
                page_id=456,
                city='Ижевск',
                address='ул. Новая, 123',
                name='Рынок',
                coordinates=[56.85, 53.2],
            ),
        ],
    }


def test_sync_and_schedule_from_cache_without_network(
    client, operator, monkeypatch, directory_data
):
    source = Mock(return_value=directory_data)
    monkeypatch.setattr('prices.worker_http.exchange.collect', source)
    monkeypatch.setattr('prices.worker_http.exchange.ready', lambda: False)
    url = reverse('admin:prices_sync_shops')
    assert client.get(url).status_code == 405
    for _ in range(2):
        assert client.post(url).status_code == 302
    tick()
    source.assert_not_called()
    monkeypatch.setattr('prices.worker_http.exchange.ready', lambda: True)
    tick()
    tick()
    assert Shop.directory().count() == 2
    source.assert_called_once()
    schedule_url = reverse('admin:prices_collectionschedule_add')
    html = client.get(schedule_url).content.decode()
    assert 'Обновить города и магазины' in html and 'ул. Новая, 123' in html
    assert 'data-city="Ижевск"' in html
    assert 'data-schedule-form' in html and 'class="schedule-kind"' in html
    assert 'data-daily-fields' in html and 'data-interval-fields' in html
    data = {
        'store': 456,
        'interval': '2',
        'interval_unit': 'hours',
        'kind': 'interval',
        'daily_time': '09:00',
        'enabled': 'on',
        '_continue': '1',
    }
    response = client.post(schedule_url, data)
    assert response.status_code == 302, response.context['adminform'].form.errors
    schedule = CollectionSchedule.objects.get()
    assert schedule.enabled and schedule.interval_minutes == 120
    assert schedule.point.category_url.endswith('/456') and schedule.point.city.name == 'Ижевск'
    assert schedule.point.coordinates == [56.85, 53.2]
    assert client.post(schedule_url, data).status_code == 200
    assert CollectionSchedule.objects.count() == 1
    change = reverse('admin:prices_collectionschedule_change', args=[schedule.pk])
    assert client.post(change, {**data, 'store': 354}).status_code == 302
    schedule.refresh_from_db()
    assert schedule.point.city.name == 'Москва'
    source.assert_called_once()


def test_refresh_replaces_addresses_and_keeps_known_store_id(stores, directory_data):
    from prices.directory import save_shops

    directory_data['rows'][1].update(
        page_id=51, city='Казань', address='г Казань, ул Спартаковская, д 6'
    )
    save_shops(directory_data)
    assert Shop.objects.get(pk=51).store_id == '2285'
    assert not Shop.objects.filter(pk=57).exists()
    assert Shop.directory().count() == 2


def test_changed_shop_address_clears_old_api_code(stores, directory_data):
    from prices.directory import save_shops

    directory_data['rows'][1]['page_id'] = 51
    save_shops(directory_data)
    assert Shop.objects.get(pk=51).store_id == ''


def test_directory_permission_and_failed_refresh_preserve_cache(client, monkeypatch, stores):
    user = get_user_model().objects.create(username='viewer', is_staff=True)
    client.force_login(user)
    url = reverse('admin:prices_sync_shops')
    old = list(Shop.objects.values())
    assert client.post(url).status_code == 403
    assert not DirectorySync.objects.exists()
    user.user_permissions.add(Permission.objects.get(codename='change_collectionpoint'))
    client.post(url)
    monkeypatch.setattr('prices.worker_http.exchange.ready', lambda: True)
    monkeypatch.setattr(
        'prices.worker_http.exchange.collect', Mock(side_effect=ValueError('Chrome HTTP 403'))
    )
    tick()
    page = client.get(reverse('admin:prices_collectionpoint_changelist')).content.decode()
    assert 'Не удалось обновить список' in page
    assert 'Chrome' not in page and 'HTTP 403' not in page
    assert list(Shop.objects.values()) == old


@pytest.mark.parametrize('bad', ['empty', 'duplicate', 'missing', 'coordinates', 'blank'])
def test_invalid_directory_preserves_previous_data(stores, directory_data, bad):
    from prices.directory import save_shops

    old = list(Shop.objects.values())
    rows = directory_data['rows']
    if bad == 'empty':
        rows.clear()
    elif bad == 'duplicate':
        rows[0]['page_id'] = rows[1]['page_id']
    elif bad == 'missing':
        rows.pop()
    elif bad == 'coordinates':
        rows[1]['coordinates'] = [111, 200]
    else:
        rows[1]['address'] = ' '
    with pytest.raises(ValueError):
        save_shops(directory_data)
    assert list(Shop.objects.values()) == old


def test_directory_does_not_accept_files(client, operator):
    html = client.get(reverse('admin:prices_collectionschedule_add')).content.decode()
    assert 'type="file"' not in html
    upload = SimpleUploadedFile('city.html', b'<html></html>', content_type='text/html')
    response = client.post(reverse('admin:prices_sync_shops'), {'page': upload})
    assert response.status_code == 400
    assert not DirectorySync.objects.exists()
    assert not Shop.objects.exists()


def test_existing_schedule_without_synced_address(client, operator):
    shop = Shop.objects.create(page_id=51, city='Казань', address='ул. Старая, 1', name='Магазин')
    point = CollectionPoint.objects.create(
        category_url=shop.url, transport='browser_api', **shop.point_defaults()
    )
    add_point = reverse('admin:prices_collectionpoint_add')
    assert shop.address not in client.get(add_point).content.decode()
    add = reverse('admin:prices_collectionschedule_add')
    data = {'point': point.pk, 'kind': 'daily', 'daily_time': '09:00'}
    assert client.post(add, data).status_code == 302
    schedule = CollectionSchedule.objects.get()
    change = reverse('admin:prices_collectionschedule_change', args=[schedule.pk])
    data['daily_time'] = '13:30'
    assert client.post(change, data).status_code == 302
    schedule.refresh_from_db()
    assert schedule.point == point
    assert schedule.daily_time.strftime('%H:%M') == '13:30'


def test_schedule_validates_only_active_fields(client, operator, stores):
    url = reverse('admin:prices_collectionschedule_add')
    daily = {'store': 51, 'kind': 'daily', 'daily_time': '13:30'}
    assert client.post(url, daily).status_code == 302
    obj = CollectionSchedule.objects.get()
    assert obj.daily_time.strftime('%H:%M') == '13:30'
    change = reverse('admin:prices_collectionschedule_change', args=[obj.pk])
    data = {'store': 51, 'kind': 'interval', 'interval': '2', 'interval_unit': 'hours'}
    assert client.post(change, data).status_code == 302
    obj.refresh_from_db()
    assert obj.interval_minutes == 120
    assert obj.daily_time.strftime('%H:%M') == '13:30'
    assert client.post(change, {**daily, 'daily_time': ''}).status_code == 200
