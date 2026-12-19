import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit


def cdn_url(value):
    url = str(value or '').strip()
    if len(url) <= 1000 and url.startswith(
        ('https://catalog-images.x5static.net/product/', 'https://tsx.x5static.net/i/')
    ):
        return url
    return ''


def validate_source_url(url):
    parts = urlsplit(url)
    if (
        parts.scheme != 'https'
        or parts.netloc != 'www.perekrestok.ru'
        or not (
            parts.path.startswith(('/catalog/', '/product/'))
            or re.fullmatch(r'/shops/shop/\d+/?', parts.path)
        )
        or parts.query
        or parts.fragment
    ):
        raise ValueError(
            'Нужна HTTPS-ссылка на каталог, товар или страницу магазина www.perekrestok.ru без параметров.'
        )
    return url


def money(value):
    if value is None or value == '':
        return None
    value = re.sub(r'[\s\u202f₽]', '', str(value)).replace(',', '.')
    try:
        result = Decimal(value)
        if not result.is_finite() or result <= 0 or result >= Decimal('10000000000'):
            raise ValueError
        if result.as_tuple().exponent < -2:
            raise ValueError
        return result.quantize(Decimal('.01'))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f'Некорректная цена «{value[:80]}»') from error


def clean(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def price_quality(price, unit_price):
    match = re.fullmatch(r'([\d\s.,]+)\s*₽\s*/\s*шт', clean(unit_price))
    if price is not None and match:
        try:
            if money(match.group(1)) != price:
                return 'Цена расходится с ценой за штуку в исходных данных.'
        except ValueError:
            return 'Не удалось проверить цену за штуку.'
    return ''


def normalize_row(row):
    url = validate_source_url(str(row.get('url', '')))
    match = re.search(r'--(\d+)/?$', urlsplit(url).path)
    if not match or not urlsplit(url).path.startswith('/product/'):
        raise ValueError('У товара не найден ID в ссылке источника.')
    name = clean(row.get('name'))
    if not name or len(name) > 500:
        raise ValueError('Отсутствует или слишком длинное название товара.')
    attributes = row.get('attributes') or {}
    unit_price = clean(row.get('unit_price'))
    unit_match = re.search(r'/\s*(.+)$', unit_price)
    unit = clean(row.get('unit') or (unit_match.group(1) if unit_match else 'не указана'))
    package = clean(
        row.get('weight')
        or row.get('package')
        or (attributes.get('Вес') if isinstance(attributes, dict) else '')
    )
    conditional = row.get('conditional', False)
    if not isinstance(conditional, bool):
        if str(conditional).lower() not in ('true', 'false', '1', '0', ''):
            raise ValueError('Условность цены должна быть true или false.')
        conditional = str(conditional).lower() in ('true', '1')
    price = money(row.get('price'))
    available = row.get('available', price is not None)
    if not isinstance(available, bool):
        available = str(available).lower() in ('true', '1')
    return {
        'source_id': match.group(1),
        'url': url,
        'name': name,
        'category': clean(row.get('category'))[:500],
        'description': clean(row.get('description')),
        'attributes': attributes,
        'price': price,
        'old_price': money(row.get('old_price')),
        'unit': unit[:80],
        'unit_price': unit_price[:200],
        'package': package[:200],
        'promotion': clean(row.get('promotion'))[:500],
        'conditional': conditional,
        'available': available,
        'image_source': cdn_url(row.get('image_source')),
    }


def collect(point):
    from .parser_api import normalize_result

    if point.transport != point.Transport.BROWSER_API:
        raise ValueError('Для сбора выберите магазин из справочника.')
    point.full_clean()
    return normalize_result(point, browser_collect(point))


def browser_collect(point):
    from .models import Shop
    from .worker_http import exchange

    coordinates = point.coordinates
    if not coordinates:
        page_id = point.category_url.rstrip('/').split('/')[-1]
        coordinates = (
            Shop.directory().filter(pk=page_id).values_list('coordinates', flat=True).first()
        )

    params = {
        'city': point.city.name,
        'storeId': point.source_store_id,
        'address': point.address,
        'coordinates': coordinates,
    }
    return exchange.collect(point.category_url, params)


def run_parser(driver, options):
    from selenium.webdriver.support.ui import WebDriverWait

    from .parser_api import check_store

    if not options.get('coordinates'):
        raise ValueError('Нет координат магазина. Обновите список в админке.')
    script = Path(__file__).resolve().parents[1] / 'parser/perekrestok_parser.js'
    driver.execute_script(script.read_text(encoding='utf-8'))
    deadline = monotonic() + 1800

    def call(method, params):
        driver.execute_script(
            'window.priceWatch = null; PerekrestokParser[arguments[0]](arguments[1]).then('
            'result => window.priceWatch = {result}, '
            'error => window.priceWatch = {error: String(error.message || error)})',
            method,
            params,
        )
        response = WebDriverWait(driver, deadline - monotonic(), poll_frequency=1).until(
            lambda browser: browser.execute_script('return window.priceWatch'),
            'Превышено время ожидания каталога.',
        )
        if 'error' in response:
            raise ValueError(response['error'])
        return response['result']

    store = call('resolveStore', options['coordinates'])
    check_store(options['city'], options['address'], options['storeId'], store or {})
    return call('run', {'city': options['city'], 'store': store})
