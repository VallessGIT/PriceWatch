import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from prices.chrome import request
from prices.worker_http import Exchange, serve


def test_http_job_lifecycle():
    channel = Exchange()
    with serve(channel, ('127.0.0.1', 0)) as (_, port), ThreadPoolExecutor(1) as pool:
        assert not channel.ready()
        assert request('/job', port=port) is None
        assert channel.ready()
        channel.last_poll -= 11
        assert not channel.ready()
        for result in [{'rows': [{'name': 'Молоко'}]}, {'error': 'HTTP 403'}]:
            collected = pool.submit(channel.collect, 'https://www.perekrestok.ru/shops', {}, 4)
            for _ in range(50):
                job = request('/job', port=port)
                if job:
                    break
                time.sleep(0.01)
            assert job['url'].endswith('/shops')
            assert request('/job', port=port) is None
            request('/result/old', {'rows': []}, port=port)
            assert not collected.done()
            request('/result/' + job['id'], result, port=port)
            if 'error' in result:
                with pytest.raises(ValueError, match='403'):
                    collected.result()
            else:
                assert collected.result() == result
        with pytest.raises(TimeoutError):
            channel.collect('url', {}, timeout=0)
        assert request('/job', port=port) is None
