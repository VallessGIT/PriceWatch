from base64 import b64encode
from collections import Counter
from datetime import datetime, time, timedelta
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET

from .analytics import chart_png, summarize
from .catalog import category_name, history_order
from .comparison import comparison_context
from .models import City, CollectionPoint, PriceObservation, Product


def positive_id(value):
    try:
        result = int(value)
        if result <= 0:
            raise ValueError
        return result
    except (ValueError, TypeError) as error:
        raise Http404('Некорректный идентификатор.') from error


def selection(request, *, product=None):
    city_id = positive_id(request.GET['city']) if request.GET.get('city') else None
    if city_id:
        get_object_or_404(City, pk=city_id)
    points = CollectionPoint.objects.select_related('city').filter(enabled=True)
    catalog_points = points.exclude(
        name=CollectionPoint.IMPORT_NAME, city__isnull=True, context_confirmed=False
    )
    selectable_points = catalog_points
    if city_id:
        points = points.filter(city_id=city_id)
        selectable_points = selectable_points.filter(city_id=city_id)
    available_modes = catalog_points.order_by().values_list('fulfillment', flat=True).distinct()
    fulfillment = request.GET.get('fulfillment', '')
    if fulfillment not in ('', 'pickup', 'delivery', 'unknown', 'retail'):
        raise Http404('Неизвестный способ получения.')
    if fulfillment:
        points = points.filter(fulfillment=fulfillment)
        selectable_points = selectable_points.filter(fulfillment=fulfillment)
    history = PriceObservation.objects.filter(point_id=OuterRef('pk'))
    if product is not None:
        selectable_points = selectable_points.filter(Exists(history.filter(product=product)))

    if request.GET.get('point'):
        point = get_object_or_404(points, pk=positive_id(request.GET['point']))
    else:
        preferred_points = selectable_points.filter(context_confirmed=True, is_demo=False)
        if product is None:
            preferred_points = (
                preferred_points.filter(Exists(history))
                .annotate(
                    collections=Count(
                        'runs',
                        filter=Q(
                            runs__status__in=['success', 'partial'],
                            runs__finished_at__gte=period_window('30')[0],
                        ),
                    )
                )
                .order_by('-collections', 'city__name', 'name', 'pk')
            )
        point = preferred_points.first() or selectable_points.first()
    return {
        'cities': City.objects.filter(pk__in=catalog_points.values('city_id')),
        'points': selectable_points if product is not None else catalog_points,
        'point': point,
        'city_id': city_id,
        'available_modes': available_modes,
        'fulfillment': fulfillment or (point.fulfillment if point else ''),
        'fulfillment_filter': fulfillment,
    }


def location_filters(context):
    point = context['point']
    return {
        key: value
        for key, value in {
            'point': point.pk if point else None,
            'city': context['city_id'],
            'fulfillment': context['fulfillment_filter'],
        }.items()
        if value
    }


@require_GET
def analytics(request):
    return render(request, 'prices/analytics.html', comparison_context(request.GET))


@require_GET
def catalog(request):
    context = selection(request)
    point = context['point']
    query = request.GET.get('q', '').strip()[:200]
    ranking = history_order(point, period_window('30')) if point else []
    categories = Counter(row[4] for row in ranking)
    category = request.GET.get('category', '')[:500]
    if category in categories:
        ranking = [row for row in ranking if row[4] == category]
    else:
        category = ''
    if query:
        matches = set(
            Product.objects.filter(search_name__contains=query.casefold()).values_list(
                'pk', flat=True
            )
        )
        ranking = [entry for entry in ranking if entry[0] in matches]
    page = Paginator(ranking, 20).get_page(request.GET.get('page'))
    products = Product.objects.in_bulk([pk for pk, *_ in page])
    items = []
    for pk, latest_id, changes, measurements, _ in page:
        product = products[pk]
        product.latest_id = latest_id
        product.changes = changes
        product.measurements = measurements
        items.append(product)
    page.object_list = items
    comparable = PriceObservation.objects.filter(
        point_id=OuterRef('point_id'),
        product_id=OuterRef('product_id'),
        unit=OuterRef('unit'),
        package=OuterRef('package'),
        conditional=OuterRef('conditional'),
        promotion=OuterRef('promotion'),
        quality_note='',
        price__isnull=False,
    ).order_by('-observed_at', '-pk')
    observations = (
        PriceObservation.objects.filter(pk__in=[item.latest_id for item in items])
        .annotate(previous_price=Subquery(comparable.values('price')[1:2]))
        .in_bulk()
    )
    for product in items:
        latest = product.latest = observations[product.latest_id]
        product.change = (
            latest.price - latest.previous_price
            if latest.price is not None
            and not latest.quality_note
            and latest.previous_price is not None
            else None
        )
    filters = location_filters(context)
    if category:
        filters['category'] = category
    if query:
        filters['q'] = query
    context.update(
        {
            'categories': sorted(categories.items()),
            'category': category,
            'page': page,
            'products': items,
            'query': query,
            'page_numbers': page.paginator.get_elided_page_range(
                page.number, on_each_side=2, on_ends=1
            ),
            'updated': max((item.latest.observed_at for item in items), default=None),
            'product_query': urlencode(
                {**filters, 'catalog_page': page.number} if page.number > 1 else filters
            ),
            'page_query': urlencode(filters),
        }
    )
    return render(request, 'prices/catalog.html', context)


def series_key(observation):
    return observation.unit, observation.package, observation.conditional, observation.promotion


def period_window(period):
    if period == 'all':
        return None
    if period not in ('7', '30', '90'):
        raise Http404('Неизвестный период.')
    tomorrow = timezone.localdate() + timedelta(days=1)
    end = timezone.make_aware(datetime.combine(tomorrow, time.min))
    return end - timedelta(days=int(period)), end


def store_prices(product, point, sample):
    if not sample or point.is_demo or not point.context_confirmed or point.fulfillment != 'retail':
        return []
    latest = (
        product.observations.filter(
            point__enabled=True,
            point__context_confirmed=True,
            point__is_demo=False,
            point__fulfillment='retail',
            point__city__isnull=False,
            run__status__in=['success', 'partial'],
        )
        .exclude(run__trigger__in=['import', 'demo'])
        .select_related('point__city')
        .order_by('point_id', '-observed_at', '-pk')
        .distinct('point_id')
    )
    cutoff = timezone.now() - timedelta(hours=24)
    rows = []
    current = False
    for item in latest:
        if item.point_id == point.pk:
            current = (
                item.pk == sample.pk
                and not item.conditional
                and not item.quality_note
                and item.price is not None
            )
            continue
        if (item.unit, item.package) != (sample.unit, sample.package):
            continue
        if item.conditional or item.quality_note or item.price is None:
            continue
        item.stale = item.observed_at < cutoff
        rows.append(item)
    if not current:
        return []
    for item in rows:
        item.difference = None
        if item.available and sample.available and not item.stale and sample.observed_at >= cutoff:
            item.difference = item.price - sample.price
    return sorted(
        rows,
        key=lambda x: (
            x.point.city_id != point.city_id,
            x.point.city.name,
            x.stale,
            not x.available,
            x.price,
        ),
    )


def product_context(request, pk, *, chart_only=False):
    product = get_object_or_404(Product, pk=pk)
    context = selection(request, product=product)
    point = context['point']
    observations = (
        product.observations.filter(point=point) if point else PriceObservation.objects.none()
    )
    representatives = {}
    for observation in observations.order_by('-observed_at', '-pk').iterator():
        representatives.setdefault(series_key(observation), observation)
    if request.GET.get('series'):
        selected = get_object_or_404(observations, pk=positive_id(request.GET['series']))
        sample = representatives.get(series_key(selected), selected)
    else:
        sample = next(iter(representatives.values()), None)
    period = request.GET.get('period', '30')
    window = period_window(period)
    series = observations.none()
    if sample:
        series = observations.filter(
            unit=sample.unit,
            package=sample.package,
            conditional=sample.conditional,
            promotion=sample.promotion,
        )
        if window:
            series = series.filter(observed_at__gte=window[0], observed_at__lt=window[1])
    data = list(series.order_by('-observed_at', '-pk'))
    valid = [item for item in data if item.price is not None and not item.quality_note]
    can_zoom = (
        window is not None
        and len(valid) > 1
        and data[0].observed_at - data[-1].observed_at < (window[1] - window[0]) / 3
    )
    full_scale = request.GET.get('scale') == 'full'
    if chart_only:
        return {'chart_data': data, 'window': window, 'zoomed': can_zoom and not full_scale}
    start = end = None
    if window:
        start, end = window[0].date(), window[1].date() - timedelta(days=1)
    elif data:
        start = timezone.localdate(data[-1].observed_at)
        end = timezone.localdate(data[0].observed_at)
    previous_change = (
        valid[0].price - valid[1].price if len(valid) > 1 and sample.pk == valid[0].pk else None
    )
    location = location_filters(context)
    if request.GET.get('category') == category_name(product.category):
        location['category'] = request.GET['category']
    if request.GET.get('q'):
        location['q'] = request.GET['q'][:200]
    history_filters = location.copy()
    catalog_page = request.GET.get('catalog_page', '')
    if catalog_page.isdecimal() and len(catalog_page) <= 8:
        location['page'] = history_filters['catalog_page'] = catalog_page
    if sample:
        history_filters['series'] = sample.pk
    if full_scale:
        history_filters['scale'] = 'full'
    chart_filters = {**history_filters, 'period': period}
    scale_filters = chart_filters.copy()
    if full_scale:
        scale_filters.pop('scale')
    else:
        scale_filters['scale'] = 'full'
    context.update(
        {
            'product': product,
            'series_options': list(representatives.values()),
            'sample': sample,
            'period': period,
            'window': window,
            'can_zoom': can_zoom,
            'zoomed': can_zoom and not full_scale,
            'scale_query': urlencode(scale_filters),
            'period_start': start,
            'period_end': end,
            'period_days': (end - start).days + 1 if start else 0,
            'history': Paginator(data, 25).get_page(request.GET.get('page')),
            'stats': summarize(data),
            'chart_data': data,
            'previous_change': previous_change,
            'catalog_query': urlencode(location),
            'period_query': urlencode(history_filters),
            'chart_query': urlencode(chart_filters),
        }
    )
    return context


@require_GET
def product_detail(request, pk):
    context = product_context(request, pk)
    context['store_prices'] = store_prices(context['product'], context['point'], context['sample'])
    return render(request, 'prices/product.html', context)


@require_GET
def product_chart(request, pk):
    context = product_context(request, pk, chart_only=True)
    points = [] if request.GET.get('interactive') == '1' else None
    image = chart_png(
        context['chart_data'],
        window=context['window'],
        zoomed=context['zoomed'],
        compact=request.GET.get('compact') == '1',
        points=points,
    )
    if points is not None:
        return JsonResponse({'png': b64encode(image).decode('ascii'), 'points': points})
    return HttpResponse(image, content_type='image/png')
