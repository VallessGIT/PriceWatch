"""Публичная карта и список магазинов в Google Chrome."""

import base64
import json
import time
from email.utils import parsedate_to_datetime
from functools import partial
from urllib.parse import urlsplit

SHOPS_URL = 'https://www.perekrestok.ru/shops'


class RateLimited(Exception):
    pass


def retry_delay(value, attempt):
    value = (value or '').strip()
    if value.isdecimal():
        return max(1, int(value))
    try:
        return max(1, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return 60 * 2**attempt


def retry(operation, deadline):
    for attempt in range(4):
        if time.monotonic() >= deadline:
            raise TimeoutError('Истекло время сбора адресов.')
        try:
            return operation()
        except RateLimited as exc:
            delay = retry_delay(exc.args[0], attempt)
            if attempt == 3 or time.monotonic() + delay >= deadline:
                raise ValueError('HTTP 429. Магазин ограничил число запросов.') from exc
            print(f'HTTP 429. Повтор через {delay:.0f} с.')
            time.sleep(delay)


def response(driver, path):
    """JSON, который сайт загрузил при открытии карты или следующей страницы."""
    from selenium.webdriver.support.ui import WebDriverWait

    request_id = None

    def finished(browser):
        nonlocal request_id
        for entry in browser.get_log('performance'):
            message = json.loads(entry['message'])['message']
            params = message['params']
            if message['method'] == 'Network.responseReceived':
                url = urlsplit(params['response']['url'])
                if url.hostname != 'www.perekrestok.ru':
                    continue
                if (
                    url.path.endswith(path)
                    or params['type'] == 'Document'
                    or url.path.endswith('/geo/city')
                ):
                    reply = params['response']
                    if reply['status'] == 429:
                        headers = {k.lower(): v for k, v in reply['headers'].items()}
                        raise RateLimited(headers.get('retry-after'))
                    if reply['status'] >= 400:
                        raise ValueError(f'Магазины недоступны. HTTP {reply["status"]}')
                if url.path.endswith(path):
                    request_id = params['requestId']
            elif (
                message['method'] == 'Network.loadingFinished' and params['requestId'] == request_id
            ):
                return True
        return False

    WebDriverWait(driver, 30).until(finished, f'Сайт не вернул {path}.')
    data = driver.execute_cdp_cmd('Network.getResponseBody', {'requestId': request_id})
    body = base64.b64decode(data['body']) if data['base64Encoded'] else data['body']
    return json.loads(body)['content']


def row(shop):
    lon, lat = shop['location']['coordinates']
    return {
        'page_id': shop['id'],
        'city': shop['city']['name'],
        'name': shop['title'] or shop['address'],
        'address': shop['address'],
        'coordinates': [lat, lon],
    }


def city_pages(driver):
    from selenium.webdriver.support.ui import WebDriverWait

    wait = WebDriverWait(driver, 10)

    def cities():
        driver.execute_script("document.querySelector('.shops-page__city-button').click()")
        return wait.until(
            lambda d: d.execute_script(
                "return Array.from(document.querySelectorAll('a.city-item'), a => a.pathname)"
            )
        )

    paths = sorted(cities(), key=lambda path: path == '/shops')
    for path in paths:
        driver.execute_script(
            """
            Array.from(document.querySelectorAll('a.city-item'))
                .find(a => a.pathname === arguments[0]).click()
        """,
            path,
        )
        page = response(driver, '/shop')
        while True:
            yield page['items']
            if not page['paginator']['nextPageExists']:
                break
            wait.until(
                lambda d: d.execute_script("""
                const button = Array.from(document.querySelectorAll('button'))
                    .find(b => b.innerText === 'Показать ещё' && !b.disabled);
                if (button) button.click();
                return !!button;
            """)
            )
            page = response(driver, '/shop')
        if path != paths[-1]:
            cities()


def card(driver, page_id):
    result = driver.execute_async_script(
        """
        const done = arguments[1];
        fetch('/shops/shop/' + arguments[0], {signal: AbortSignal.timeout(15000)})
          .then(async r => {
            if (r.status === 429) return done({retry: r.headers.get('Retry-After')});
            if (!r.ok) throw Error('HTTP ' + r.status);
            const html = await r.text();
            const script = html.split('window.__INITIAL_STATE__ = ')[1];
            if (!script) throw Error('Нет данных магазина');
            done({state: script.split('</script>')[0]});
          }).catch(e => done({error: e.message}));
    """,
        page_id,
    )
    if 'retry' in result:
        raise RateLimited(result['retry'])
    if 'error' in result:
        raise ValueError(f'Магазин {page_id}. {result["error"]}')
    data, _ = json.JSONDecoder().raw_decode(result['state'])
    return data['shop']['data'][str(page_id)]


def collect_shops(driver):
    deadline = time.monotonic() + 1800
    rows = {}

    def from_map():
        driver.get(SHOPS_URL)
        points = response(driver, '/shop/points')['items']
        ids = {point['id'] for point in points if point['isCatalogAvailable']}
        if not ids:
            raise ValueError('Карта не вернула магазинов с каталогом.')
        for shops in city_pages(driver):
            if time.monotonic() >= deadline:
                raise TimeoutError('Истекло время сбора адресов.')
            for shop in shops:
                if shop['id'] in ids:
                    rows[shop['id']] = row(shop)
            time.sleep(0.55)
        return ids

    ids = retry(from_map, deadline)
    for page_id in sorted(ids - rows.keys()):
        shop = retry(partial(card, driver, page_id), deadline)
        if shop['id'] != page_id or not shop['isCatalogAvailable']:
            raise ValueError(f'Карточка магазина {page_id} не совпадает с картой.')
        rows[page_id] = row(shop)
        time.sleep(0.8)
    return {'rows': [rows[key] for key in ids], 'total': len(ids)}
