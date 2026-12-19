"""Сравнение одинаковых товаров из последних каталогов магазинов."""

from collections import Counter
from datetime import timedelta
from itertools import combinations
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db import connection

from .catalog import category_name
from .models import CollectionRun


def latest_runs():
    runs = list(
        CollectionRun.objects.filter(
            point__enabled=True,
            point__is_demo=False,
            point__context_confirmed=True,
            point__fulfillment='retail',
            point__city__isnull=False,
            trigger__in=['manual', 'schedule'],
            status__in=['success', 'partial'],
            finished_at__isnull=False,
            product_count__gt=0,
        )
        .exclude(context_snapshot__has_key='demo_timeline')
        .select_related('point__city')
        .defer('context_snapshot')
        .order_by('point_id', '-finished_at', '-pk')
        .distinct('point_id')
    )
    if not runs:
        return []
    # Даже у локальной копии базы есть последний доступный срез.
    start = max(r.finished_at for r in runs) - timedelta(days=1)
    return [r for r in runs if r.finished_at >= start]


def common_products(runs):
    # Порядок цен в массиве совпадает с порядком магазинов в latest_runs.
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT p.id, p.name, p.category, common.amounts, common.discount
            FROM (
                SELECT o.product_id, array_agg(o.price ORDER BY o.point_id) AS amounts,
                       bool_or(o.old_price > o.price) AS discount
                FROM prices_priceobservation o
                JOIN prices_collectionrun r ON r.id = o.run_id AND r.point_id = o.point_id
                WHERE o.run_id = ANY(%s) AND o.available AND NOT o.conditional
                  AND o.price IS NOT NULL AND o.quality_note = ''
                  AND o.timestamp_origin IN ('selenium', 'collection')
                GROUP BY o.product_id
                HAVING count(*) = %s AND count(DISTINCT o.point_id) = %s
                   AND count(DISTINCT (o.unit, o.package)) = 1
            ) common
            JOIN prices_product p ON p.id = common.product_id
            """,
            [[r.pk for r in runs], len(runs), len(runs)],
        )
        return cursor.fetchall()


def bar(label, count, total):
    return {'label': label, 'count': count, 'total': total, 'percent': 100 * count / total}


def compare(runs, category, page_number):
    shops = [r.point for r in runs]
    pairs = list(combinations(range(len(shops)), 2))
    differences = Counter()
    minima = Counter()
    categories = Counter()
    varied = Counter()
    gaps = []
    total = without_discount = 0

    for pk, name, section, prices, discount in common_products(runs):
        group = category_name(section)
        low, high = min(prices), max(prices)
        categories[group] += 1
        if low != high:
            varied[group] += 1
        if category and group != category:
            continue
        total += 1
        if low == high:
            continue
        without_discount += not discount
        for i, j in pairs:
            differences[i, j] += prices[i] != prices[j]
        for i, price in enumerate(prices):
            minima[i] += price == low
        gaps.append(
            {
                'id': pk,
                'name': name,
                'low': low,
                'high': high,
                'cheapest': shops[prices.index(low)],
                'dearest': shops[prices.index(high)],
                'gap': high - low,
                'percent': (high - low) * 100 / low,
            }
        )

    pair_bars = []
    for same, label in [(True, 'В одном городе'), (False, 'В разных городах')]:
        counts = [
            differences[i, j] for i, j in pairs if (shops[i].city_id == shops[j].city_id) == same
        ]
        if counts and total:
            pair_bars.append(bar(label, sum(counts), total * len(counts)))
    stores = []
    if gaps:
        stores = [bar(shop.report_label, minima[i], len(gaps)) for i, shop in enumerate(shops)]
        stores.sort(key=lambda row: -row['count'])
    sections = [bar(k, varied[k], n) for k, n in categories.items()]
    sections.sort(key=lambda row: (-row['total'], row['label']))
    gaps.sort(key=lambda row: (-row['percent'], row['id']))
    page = Paginator(gaps, 20).get_page(page_number)
    return {
        'total': total,
        'different': len(gaps),
        'share': 100 * len(gaps) / total if total else 0,
        'double': sum(g['high'] >= 2 * g['low'] for g in gaps),
        'without_discount': without_discount,
        'pairs': pair_bars,
        'stores': stores,
        'sections': sections,
        'page': page,
        'page_numbers': page.paginator.get_elided_page_range(
            page.number, on_each_side=1, on_ends=1
        ),
    }


def comparison_context(query):
    available = latest_runs()
    for run in available:
        city = run.point.city.name
        run.short_name = run.point.name.removeprefix(city + ', ').removeprefix(city + ': ')
        run.point.report_label = f'{city}: {run.short_name}'
    if 'filter' in query or 'point' in query:
        selected = set(query.getlist('point'))
        runs = [r for r in available if str(r.point_id) in selected]
    else:
        largest = sorted(available, key=lambda r: -r.product_count)[:5]
        runs = [r for r in available if r in largest]
    ids = [r.point_id for r in runs]
    context = {
        'available': sorted(available, key=lambda r: (r.point.city.name, r.point.name)),
        'selected': ids,
        'shops_query': urlencode({'point': ids}, doseq=True),
        'category': query.get('category', '')[:500],
    }
    if len(runs) >= 2:
        context['start'] = min(r.finished_at for r in runs)
        context['end'] = max(r.finished_at for r in runs)
        filters = {'point': ids}
        if context['category']:
            filters['category'] = context['category']
        context['page_query'] = urlencode(filters, doseq=True)
        context.update(compare(runs, context['category'], query.get('page')))
    return context
