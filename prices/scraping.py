import re
from decimal import Decimal, InvalidOperation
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
