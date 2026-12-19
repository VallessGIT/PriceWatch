from django.core.cache import cache
from django.db import connection


def category_name(value):
    return value.partition(' / ')[0].strip() or 'Без категории'


def history_order(point, window):
    """Порядок товаров по графику текущей серии за выбранный период."""
    start, end = window
    # Сбор добавляет замеры в одной транзакции. Новый замер меняет ключ кеша.
    last_id = point.observations.order_by('-pk').values_list('pk', flat=True).first()
    if not last_id:
        return []
    key = f'catalog:v2:{point.pk}:{start.date()}:{last_id}'
    ranking = cache.get(key)
    if ranking is not None:
        return ranking

    # LEAD сопоставляет соседние замеры внутри одной серии. NULL разрывает график.
    # Из всех серий товара выбираем ту, которую карточка открывает по умолчанию.
    with connection.cursor() as cursor:
        cursor.execute(
            """
            WITH samples AS (
                SELECT id, product_id, unit, package, conditional, promotion, observed_at,
                       CASE WHEN quality_note = '' AND observed_at >= %s AND observed_at < %s
                            THEN price END AS amount
                FROM prices_priceobservation WHERE point_id = %s
            ), pairs AS (
                SELECT *, LEAD(amount) OVER (
                    PARTITION BY product_id, unit, package, conditional, promotion
                    ORDER BY observed_at DESC, id DESC
                ) AS previous
                FROM samples
            ), series AS (
                SELECT product_id, MAX(observed_at) AS latest_at,
                       (ARRAY_AGG(id ORDER BY observed_at DESC, id DESC))[1] AS latest_id,
                       COUNT(*) FILTER (WHERE amount <> previous) AS changes,
                       COUNT(amount) AS measurements
                FROM pairs
                GROUP BY product_id, unit, package, conditional, promotion
            ), current_series AS (
                SELECT DISTINCT ON (product_id) * FROM series
                ORDER BY product_id, latest_at DESC, latest_id DESC
            )
            SELECT product_id, latest_id, changes, measurements, prices_product.category
            FROM current_series JOIN prices_product ON prices_product.id = product_id
            ORDER BY changes DESC, measurements DESC, name, product_id
            """,
            [start, end, point.pk],
        )
        ranking = [
            (pk, latest, changes, count, category_name(category))
            for pk, latest, changes, count, category in cursor.fetchall()
        ]
    cache.set(key, ranking, timeout=3600)
    return ranking
