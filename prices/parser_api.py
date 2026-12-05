import re

from .scraping import money, normalize_row


def address_parts(value):
    """Название, тип улицы и номера в порядке дом, корпус, строение."""
    text = str(value).casefold().replace('\u0451', 'е')
    text = re.sub(r'^\s*\d{6}\s*,', '', text)
    text = re.sub(r'\bвнутригородской\s+(?=р-н\b)', '', text)
    text = re.sub(r'\bспб\b', 'санкт-петербург', text)
    text = re.sub(r'\bпр[- ]к?т\b|\bпросп\b', 'проспект', text)
    text = re.sub(r'\bпр-д\b', 'проезд', text)
    text = re.sub(r'\b(?:пом|помещ|помещение|офис)\.?\s*№?\s*\d+\w*\s*$', '', text)
    text = re.sub(r'\b(?:дом|д|здание|зд)\.?\s*(?=\d)', '', text)
    text = re.sub(r'(?<=\d)(?=к\d|стр\d)', ' ', text)
    text = re.sub(r'\b(?:к|корп|корпус)\.?\s*(?=\d)', 'корпус ', text)
    text = re.sub(r'\b(?:стр|строение)\.?\s*(?=\d)', 'строение ', text)
    text = re.sub(r'\b(\d+)\s+([а-я])(?=\s*(?:,|$))', r'\1\2', text)
    text = re.sub(r'\bлит(?:ер|ера)?\b', 'литера', text)
    types = {'ул': 'улица', 'пл': 'площадь', 'пер': 'переулок', 'ш': 'шоссе', 'пр': 'проспект'}
    letters = set(re.findall(r'\bлитера\W+([а-яa-z])\b', text))
    text = re.sub(r'\bлитера\W+[а-яa-z]\b', '', text)
    words, roads, numbers = set(), set(), []
    for token in re.findall(r'[а-яa-z0-9]+(?:/\d+)?', text):
        token = types.get(token, token)
        if token in ('г', 'город', 'россия', 'республика', 'респ'):
            continue
        if token in ('проспект', 'улица', 'площадь', 'переулок', 'шоссе', 'проезд'):
            roads.add(token)
        elif token[0].isdigit() or token in ('корпус', 'строение'):
            numbers.append(token)
        else:
            words.add(token)
    return words, roads, numbers, letters


def matches_store(city, address, actual):
    expected, roads, numbers, letters = address_parts(address)
    city_words, _, _, _ = address_parts(city)
    words, actual_roads, actual_numbers, actual_letters = address_parts(actual)
    region = re.sub(r'^\s*\d{6}\s*,', '', str(actual)).partition(',')[0]
    if re.search(r'\b(?:респ|республика|обл|область|край)\b', region.casefold()):
        words -= address_parts(region)[0] - expected - city_words
    return bool(
        city_words
        and expected - city_words
        and (expected | city_words) == words
        and numbers
        and numbers == actual_numbers
        and (not letters or bool(letters & actual_letters))
        and (not roads or not actual_roads or roads == actual_roads)
    )


def check_store(city, address, store_id, store):
    code = str(store.get('storeId') or '')
    if not re.fullmatch(r'[0-9]+|B[0-9]{3}', code) or (store_id and code != store_id):
        raise ValueError('SAP-код магазина API не совпадает с точкой.')
    if not store.get('address'):
        raise ValueError('API не вернул адрес магазина для проверки.')
    if not matches_store(city, address, store['address']):
        raise ValueError('Адрес магазина API не совпадает с точкой.')
    return code


def normalize_result(point, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('meta'), dict):
        raise ValueError('В ответе каталога нет данных о магазине.')
    meta = payload['meta']
    rows = payload.get('rows')
    if not isinstance(rows, list) or not rows:
        raise ValueError('Каталог магазина не вернул товаров.')
    if not point.city_id or str(meta.get('city', '')).casefold() != point.city.name.casefold():
        raise ValueError('Город отчета API не совпадает с точкой.')
    expected_id = check_store(point.city.name, point.address, point.source_store_id, meta)
    actual_address = address_parts(meta['address'])
    params = meta.get('params')
    if (
        not isinstance(params, dict)
        or str(params.get('mode')) != 'store'
        or point.fulfillment != 'retail'
    ):
        raise ValueError('Режим API не совпадает со способом получения точки.')
    if meta.get('products_total') != len(rows):
        raise ValueError('Счетчик товаров отчета не совпадает с результатом.')
    result = []
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError('Некорректная строка API.')
        if (
            str(item.get('store_id')) != expected_id
            or ('city' in item and str(item['city']).casefold() != point.city.name.casefold())
            or ('store_address' in item and address_parts(item['store_address']) != actual_address)
        ):
            raise ValueError('В результате смешаны разные магазины или города.')
        current = money(item.get('price'))
        regular = money(item.get('price_regular'))
        if current is None:
            raise ValueError('У строки API нет текущей цены.')
        discount = money(item.get('price_discount'))
        if current != (discount if discount is not None else regular):
            raise ValueError('Текущая цена не совпадает с ценой API.')
        cart_price = money(item.get('price_cart_condition'))
        unit = str(item.get('uom') or 'не указана')
        unit = {'kg': 'кг', 'KG': 'кг', 'pce': 'шт', 'PCE': 'шт', 'pcs': 'шт'}.get(unit, unit)
        row = normalize_row(
            {
                'name': item.get('name'),
                'url': item.get('product_url'),
                'price': current,
                'old_price': regular if regular and regular > current else None,
                'unit': unit,
                'package': item.get('package'),
                'available': bool(item.get('is_available')),
                'promotion': item.get('promo'),
                'conditional': False,
                'category': ' / '.join(
                    str(item.get(key) or '') for key in ('category_top', 'category')
                ).strip(' /'),
                'image_source': item.get('photo_url'),
            }
        )
        if row['source_id'] != str(item.get('plu')):
            raise ValueError('PLU товара не совпадает с ID ссылки.')
        if cart_price is not None:
            row['source_details'] = {'cart_condition_price': str(cart_price)}
        result.append(row)
    context = {
        'city': meta['city'],
        'address': meta['address'],
        'store_id': expected_id,
        'fulfillment': 'retail',
        'evidence': 'store_catalog_api',
        'categories': meta.get('perCategory', []),
        'failed': meta.get('failed', []),
        'truncated': meta.get('truncated', []),
        'sections': meta.get('sections', []),
        'params': params,
    }
    return result, context
