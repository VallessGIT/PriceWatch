from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from . import directory, scraping
from .models import (
    CollectionPoint,
    CollectionRun,
    CollectionSchedule,
    PriceObservation,
    Product,
)
from .worker_http import exchange


def context_snapshot(point):
    result = {
        'name': point.name,
        'city': str(point.city) if point.city_id else '',
        'address': point.address,
        'fulfillment': point.fulfillment,
        'confirmed': point.context_confirmed,
        'category_url': point.category_url,
        'context_marker': point.context_marker,
        'transport': point.transport,
        'source_store_id': point.source_store_id,
        'coordinates': point.coordinates,
    }
    if point.is_demo:
        result['demo'] = True
    return result


def enqueue(point, trigger=CollectionRun.Trigger.MANUAL, user=None):
    if point.is_demo:
        raise ValueError('Демо-точка не участвует в реальном сборе.')
    if not point.enabled:
        raise ValueError('Точка отключена.')
    if point.transport != point.Transport.BROWSER_API:
        raise ValueError('Для сбора выберите магазин из справочника.')
    if point.runs.filter(trigger='import').exists():
        raise ValueError('Для сбора создайте отдельную точку без архивных данных.')
    try:
        with transaction.atomic():
            return CollectionRun.objects.create(
                point=point,
                trigger=trigger,
                requested_by=user,
                context_snapshot=context_snapshot(point),
            )
    except IntegrityError:
        if CollectionRun.objects.filter(point=point, status__in=['queued', 'running']).exists():
            return None
        raise


def save_rows(run, rows, observed_at, timestamp_origin='collection'):
    seen = {}
    for row in rows:
        key = (row['source_id'], row['unit'], row['package'], row['conditional'], row['promotion'])
        if key in seen and seen[key] != row:
            raise ValueError('В одном сборе получены противоречивые цены одного товара.')
        seen[key] = row
    if not seen:
        raise ValueError('Сбор не вернул товаров.')
    with transaction.atomic():
        products = save_products(seen.values())
        observations = []
        for row in seen.values():
            item = PriceObservation(
                product=products[row['source_id']],
                point=run.point,
                run=run,
                observed_at=observed_at,
                timestamp_origin=timestamp_origin,
                source_details=row.get('source_details', {}),
                quality_note=scraping.price_quality(row['price'], row['unit_price']),
                price=row['price'],
                old_price=row['old_price'],
                unit=row['unit'],
                unit_price=row['unit_price'],
                package=row['package'],
                promotion=row['promotion'],
                conditional=row['conditional'],
                available=row['available'],
            )
            observations.append(item)
        PriceObservation.objects.bulk_create(observations, batch_size=500)
        run.status = CollectionRun.Status.SUCCESS
        run.product_count = len(seen)
        run.finished_at = timezone.now()
        run.save(update_fields=['status', 'product_count', 'finished_at'])


def save_products(rows):
    products = Product.objects.in_bulk({row['source_id'] for row in rows}, field_name='source_id')
    new, changed = [], {}
    fields = [
        'url',
        'name',
        'search_name',
        'category',
        'description',
        'attributes',
        'image_source',
    ]
    for row in rows:
        source_id = row['source_id']
        product = products.get(source_id)
        created = product is None
        if created:
            product = products[source_id] = Product(source_id=source_id)
            new.append(product)
        before = tuple(getattr(product, key) for key in fields)
        for key in ('url', 'name', 'category', 'description', 'attributes', 'image_source'):
            if created or row[key]:
                setattr(product, key, row[key])
        product.search_name = product.name.casefold()
        if product.pk and before != tuple(getattr(product, key) for key in fields):
            changed[source_id] = product
    Product.objects.bulk_create(new, batch_size=500)
    Product.objects.bulk_update(changed.values(), fields, batch_size=100)
    return products


def fail_run(run, error):
    run.status = CollectionRun.Status.FAILED
    run.error = str(error)[:2000]
    run.finished_at = timezone.now()
    run.save(update_fields=['status', 'error', 'finished_at'])


def check_schedule(run):
    if run.trigger != CollectionRun.Trigger.SCHEDULE:
        return
    schedule = CollectionSchedule.objects.filter(point_id=run.point_id).first()
    if schedule and schedule.ends_at and schedule.ends_at <= timezone.now():
        raise ValueError('Срок временного расписания истек.')
    if not schedule or not schedule.enabled:
        raise ValueError('Расписание отключено.')


def process_run(run):
    if not CollectionRun.objects.filter(pk=run.pk, status='queued').update(
        status='running', started_at=timezone.now()
    ):
        return
    run.refresh_from_db()
    try:
        if run.trigger not in (CollectionRun.Trigger.MANUAL, CollectionRun.Trigger.SCHEDULE):
            raise ValueError('Задание не относится к сбору цен магазина.')
        check_schedule(run)
        if not run.point.enabled:
            raise ValueError('Точка отключена до начала выполнения.')
        if run.context_snapshot != context_snapshot(run.point):
            raise ValueError('Контекст точки изменился после запроса. Создайте новый запрос.')
        rows, context = scraping.collect(run.point)
        with transaction.atomic():
            point = CollectionPoint.objects.select_for_update().get(pk=run.point_id)
            check_schedule(run)
            if not point.enabled or run.context_snapshot != context_snapshot(point):
                raise ValueError(
                    'Настройки точки изменились во время сбора. Результат не сохранен.'
                )
            directory.bind_store(point, context)
            run.context_snapshot = {**context_snapshot(point), 'observed': context}
            run.source_label = f'{point.transport}: {point.category_url}'
            run.save(update_fields=['source_label', 'context_snapshot'])
            save_rows(run, rows, timezone.now(), 'selenium')
            if context['failed'] or context['truncated']:
                run.status = 'partial'
                run.error = 'Получена часть каталога. Подробности в контексте запуска.'
                run.save(update_fields=['status', 'error'])
    except Exception as error:
        fail_run(run, error)


@contextmanager
def worker_lock(name='collector'):
    # Планировщик закрывает соединения Django между циклами.
    # Отдельная сессия держит блокировку до выхода из команды.
    with psycopg.connect(**connection.get_connection_params(), autocommit=True) as db:
        locked = db.execute(
            'SELECT pg_try_advisory_lock(hashtextextended(%s, 0))',
            (f'pricewatch:{name}',),
        ).fetchone()[0]
        if not locked:
            raise RuntimeError('Другой процесс уже запущен.')
        yield


def recover_interrupted():
    return CollectionRun.objects.filter(status='running').update(
        status='failed',
        finished_at=timezone.now(),
        error='Процесс сбора был прерван. Можно повторить запуск.',
    )


def next_occurrence(schedule, now):
    if schedule.kind == CollectionSchedule.Kind.INTERVAL:
        return now + timedelta(minutes=schedule.interval_minutes)
    local = now.astimezone(ZoneInfo('Europe/Moscow'))
    clock = schedule.daily_time
    if isinstance(clock, str):
        clock = datetime.strptime(clock, '%H:%M').time()
    result = datetime.combine(local.date(), clock, tzinfo=local.tzinfo)
    return result if result > local else result + timedelta(days=1)


def enqueue_due(now=None):
    now = now or timezone.now()
    for schedule in CollectionSchedule.objects.select_related('point__city').filter(enabled=True):
        with transaction.atomic():
            current = CollectionSchedule.objects.select_for_update().get(pk=schedule.pk)
            if not current.enabled:
                continue
            if current.ends_at and current.ends_at <= now:
                current.enabled = False
                current.next_run_at = None
                current.save(update_fields=['enabled', 'next_run_at'])
                continue
            if not schedule.point.enabled:
                continue
            if current.next_run_at is None:
                current.next_run_at = next_occurrence(current, now)
            elif current.next_run_at <= now:
                try:
                    requested = enqueue(schedule.point, CollectionRun.Trigger.SCHEDULE)
                    if requested is None:
                        continue
                except ValueError as error:
                    CollectionRun.objects.create(
                        point=schedule.point,
                        trigger='schedule',
                        status='failed',
                        finished_at=now,
                        error=str(error),
                        context_snapshot=context_snapshot(schedule.point),
                    )
                current.next_run_at = next_occurrence(current, now)
            current.save(update_fields=['next_run_at'])


def tick():
    enqueue_due()
    if not exchange.ready():
        return
    if directory.sync_requested():
        return
    run = (
        CollectionRun.objects.select_related('point__city')
        .filter(status='queued')
        .order_by('requested_at', 'pk')
        .first()
    )
    if run:
        process_run(run)
