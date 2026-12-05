from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from prices.models import CollectionPoint, CollectionRun
from prices.scraping import normalize_row
from prices.services import context_snapshot, save_rows


class Command(BaseCommand):
    help = 'Создать отдельную демо-точку с динамикой на основе текущих товаров.'

    def add_arguments(self, parser):
        parser.add_argument('--source-point', type=int, required=True)
        parser.add_argument('--products', type=int, default=24)

    def handle(self, *args, **options):
        source = CollectionPoint.objects.get(pk=options['source_point'])
        if source.is_demo or not 1 <= options['products'] <= 100:
            raise CommandError('Нужны реальная точка и от 1 до 100 товаров.')
        latest = source.runs.filter(status__in=['success', 'partial']).first()
        if not latest:
            raise CommandError('У исходной точки еще нет успешного сбора.')
        candidates = list(
            latest.observations.filter(available=True, quality_note='', price__isnull=False)
            .select_related('product')
            .order_by('product__category', 'product_id')
        )
        chosen, sections = [], set()
        for item in candidates:
            section = item.product.category.split(' / ')[0]
            if section not in sections:
                chosen.append(item)
                sections.add(section)
        chosen = chosen[: options['products']]
        selected = {item.product_id for item in chosen}
        for item in candidates:
            if len(chosen) >= options['products']:
                break
            if item.product_id not in selected:
                chosen.append(item)
                selected.add(item.product_id)
        if not chosen:
            raise CommandError('Нет текущих доступных цен для демонстрации.')
        with transaction.atomic():
            point, _ = CollectionPoint.objects.get_or_create(
                is_demo=True,
                name='Демо: динамика цен',
                defaults={
                    'city': source.city,
                    'fulfillment': 'retail',
                    'enabled': True,
                    'category_url': source.category_url,
                    'context_confirmed': False,
                },
            )
            if point.observations.exists():
                self.stdout.write(f'Демо уже существует в точке {point.pk}.')
                return
            now = timezone.now()
            pattern = ['-.06', '-.03', '.02', '-.01', '.04', '.01', '-.02', '.03', '-.01', '0']
            for index, delta in enumerate(pattern):
                run = CollectionRun.objects.create(
                    point=point,
                    trigger='demo',
                    status='running',
                    started_at=now,
                    source_label='Демонстрационные данные',
                    context_snapshot={
                        **context_snapshot(point),
                        'based_on_point': source.pk,
                        'based_on_run': latest.pk,
                    },
                )
                rows = []
                for position, item in enumerate(chosen):
                    factor = Decimal('1') + Decimal(delta) * Decimal(1 + position % 3)
                    price = max(Decimal('.01'), (item.price * factor).quantize(Decimal('.01')))
                    product = item.product
                    row = normalize_row(
                        {
                            'name': product.name,
                            'url': product.url,
                            'price': str(price),
                            'unit': item.unit,
                            'package': item.package,
                            'category': product.category,
                            'promotion': 'Демонстрационный сценарий',
                            'available': True,
                        }
                    )
                    row['source_details'] = {
                        'demo': True,
                        'based_on_observation': item.pk,
                        'base_price': str(item.price),
                    }
                    rows.append(row)
                save_rows(
                    run,
                    rows,
                    now - timedelta(days=(len(pattern) - index - 1) * 2),
                    'demo',
                )
        self.stdout.write(
            f'Демо для точки {point.pk}, {len(chosen)} товаров, 10 наблюдений на товар. Реальные цены не изменены.'
        )
