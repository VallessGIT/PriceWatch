import logging

from django.db import transaction
from django.utils import timezone

from .models import CollectionPoint, DirectorySync, Shop
from .parser_api import matches_store
from .shop_map import SHOPS_URL
from .worker_http import exchange

logger = logging.getLogger(__name__)


def save_shops(data):
    rows = data['rows']
    ids = {row['page_id'] for row in rows}
    if not ids or len(ids) != len(rows) or len(ids) != data['total']:
        raise ValueError('Ответ не совпадает с количеством магазинов на карте.')
    now = timezone.now()
    shops = []
    for row in rows:
        lat, lon = row['coordinates']
        if not (
            row['page_id'] > 0
            and row['city'].strip()
            and row['address'].strip()
            and row['name'].strip()
            and -90 <= lat <= 90
            and -180 <= lon <= 180
        ):
            raise ValueError('В справочнике есть некорректный адрес или координаты.')
        shops.append(Shop(**row, synced_at=now, store_id=''))
    # Коды API подтверждаются только при сборе цен. Не заменяем их номерами страниц.
    with transaction.atomic():
        previous = Shop.objects.exclude(store_id='').in_bulk()
        for shop in shops:
            old = previous.get(shop.pk)
            if (
                old
                and old.city == shop.city
                and (
                    old.address == shop.address
                    or matches_store(old.city, old.address, shop.address)
                )
            ):
                shop.store_id = old.store_id
        Shop.objects.exclude(pk__in=ids).delete()
        Shop.objects.bulk_create(
            shops,
            update_conflicts=True,
            unique_fields=['page_id'],
            update_fields=['city', 'name', 'address', 'coordinates', 'synced_at', 'store_id'],
        )


def bind_store(point, context):
    """Фиксируем код API только после проверки адреса, в транзакции с ценами."""
    code = context['store_id']
    if (
        CollectionPoint.objects.filter(
            source_store_id=code, transport='browser_api', is_demo=False, enabled=True
        )
        .exclude(pk=point.pk)
        .exists()
    ):
        raise ValueError('Этот код API уже связан с другой точкой сбора.')

    shops = Shop.directory().filter(city=point.city.name)
    page = point.category_url.rstrip('/').split('/')[-1]
    matches = [shop for shop in shops if matches_store(shop.city, shop.address, context['address'])]
    if len(matches) > 1:
        raise ValueError('Адрес API соответствует нескольким магазинам справочника.')
    shop = matches[0] if matches else None
    if page.isdecimal() and (not shop or shop.pk != int(page)):
        if shop or Shop.directory().filter(pk=page).exists():
            raise ValueError('Адрес API не совпадает с выбранным магазином справочника.')
    if shop:
        if shop.store_id and shop.store_id != code:
            raise ValueError('Код API не совпадает с ранее подтвержденным кодом магазина.')
        if Shop.directory().filter(store_id=code).exclude(pk=shop.pk).exists():
            raise ValueError('Код API уже закреплен за другим адресом.')
        if not shop.store_id:
            shop.store_id = code
            shop.save(update_fields=['store_id'])
        if page == 'catalog':
            point.category_url = shop.url
    if not point.source_store_id or (page == 'catalog' and shop):
        point.source_store_id = code
        point.save(update_fields=['source_store_id', 'category_url'])


def sync_requested():
    request = DirectorySync.objects.filter(pk=1, pending=True)
    if not request.exists():
        return False
    try:
        save_shops(exchange.collect(SHOPS_URL, {}))
    except Exception:
        logger.exception('Справочник магазинов не обновлен')
        request.update(pending=False, failed=True)
    else:
        request.update(pending=False, failed=False)
    return True
