"""Один обработчик Windows и одно окно Google Chrome."""

import json
import time
from contextlib import ExitStack
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from .shop_map import SHOPS_URL, collect_shops
from .worker_http import PORT


def request(path, data=None, port=PORT):
    body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    headers = {'X-PriceWatch': '1', 'Content-Type': 'application/json'}
    connection = HTTPConnection('127.0.0.1', port, timeout=30)
    try:
        connection.request('GET' if body is None else 'POST', path, body, headers)
        response = connection.getresponse()
        if response.status == 200:
            return json.loads(response.read())
        if response.status not in (204, 409):
            raise HTTPException(f'HTTP {response.status}')
    finally:
        connection.close()


def open_browser():
    from selenium import webdriver

    options = webdriver.ChromeOptions()
    options.set_capability('goog:loggingPrefs', {'performance': 'ALL'})
    profile = Path(__file__).resolve().parents[1] / 'output/selenium/profile'
    options.add_argument(f'--user-data-dir={profile}')
    options.add_argument('--start-minimized')
    options.add_argument('--disable-background-timer-throttling')
    return webdriver.Chrome(options=options)


def capture(driver, job):
    from .scraping import run_parser, validate_source_url

    # Для карты нужны только ответы текущего задания.
    driver.get_log('performance')
    if job['url'] == SHOPS_URL:
        return collect_shops(driver)
    url = validate_source_url(job['url'])
    driver.get(url)
    if driver.current_url.rstrip('/') != url.rstrip('/'):
        raise ValueError('Магазин перенаправил запрос на другую страницу.')
    return run_parser(driver, job['params'])


def browser_session(stack, driver):
    from selenium.common.exceptions import WebDriverException

    if driver is not None:
        try:
            if driver.window_handles:
                return driver
        except WebDriverException:
            pass
        stack.close()
    driver = stack.enter_context(open_browser())
    driver.set_page_load_timeout(30)
    driver.minimize_window()
    return driver


def main():
    print('PriceWatch готов. Для остановки нажмите Ctrl+C.')
    driver = None
    with ExitStack() as stack:
        while True:
            try:
                job = request('/job')
            except (OSError, HTTPException):
                time.sleep(5)
                continue
            if not job:
                time.sleep(1)
                continue
            print('Сбор', job['params'].get('city', 'справочника'), job['url'])
            try:
                driver = browser_session(stack, driver)
                data = capture(driver, job)
                print('Получено записей', len(data['rows']))
            except Exception as exc:
                print('Ошибка', exc)
                data = {'error': str(exc)[:1000]}
            for attempt in range(3):
                try:
                    request('/result/' + job['id'], data)
                    break
                except (OSError, HTTPException) as exc:
                    print('Не удалось передать результат', exc)
                    time.sleep(2**attempt)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
