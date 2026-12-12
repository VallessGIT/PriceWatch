import os
from pathlib import Path

import pytest


@pytest.mark.skipif(
    os.environ.get('PRICEWATCH_TEST_SELENIUM') != '1', reason='Explicit real-browser fixture check'
)
def test_catalog_selection_labels_follow_city_and_point_changes(tmp_path):
    from urllib.parse import quote

    from selenium import webdriver
    from selenium.webdriver.support.ui import Select

    options = webdriver.ChromeOptions()
    options.add_argument('--headless=new')
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    options.add_argument(f'--user-data-dir={tmp_path / "catalog-chrome"}')
    driver = webdriver.Chrome(options=options)
    html = """<form data-loading-form>
        <select name="city"><option value="">Все города</option><option value="1">Казань</option><option value="2">Москва</option></select>
        <select name="point"><option value="">Выберите точку</option><option value="5" data-city="1" selected>Магазин</option><option value="6" data-city="2">Другой</option></select>
        <select name="series"><option value="">Последний вариант</option><option value="7" selected>Упаковка</option></select>
        </form>"""
    try:
        driver.get('data:text/html;charset=utf-8,' + quote(html))
        source = Path(__file__).resolve().parents[1] / 'prices/static/prices/catalog.js'
        driver.execute_script(source.read_text(encoding='utf-8'))
        Select(driver.find_element('name', 'city')).select_by_value('1')
        point = driver.find_element('name', 'point')
        series = driver.find_element('name', 'series')
        assert point.get_attribute('value') == ''
        assert (
            point.find_element('xpath', '..').find_element('class name', 'select-value').text
            == 'Выберите точку'
        )
        assert series.get_attribute('value') == ''
        Select(point).select_by_value('5')
        assert (
            point.find_element('xpath', '..').find_element('class name', 'select-value').text
            == 'Магазин'
        )
        assert (
            series.find_element('xpath', '..').find_element('class name', 'select-value').text
            == 'Последний вариант'
        )
        Select(driver.find_element('name', 'city')).select_by_value('2')
        assert [o.get_attribute('value') for o in Select(point).options] == ['', '6']
        Select(point).select_by_value('6')
        Select(driver.find_element('name', 'city')).select_by_value('1')
        assert [o.get_attribute('value') for o in Select(point).options] == ['', '5']
    finally:
        driver.quit()
