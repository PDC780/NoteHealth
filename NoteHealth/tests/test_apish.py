import json
import pytest
from laptop_eval import apish


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(apish, '_cache', {})
    monkeypatch.setattr(apish, '_last_call', -100)
    monkeypatch.setattr(apish, 'api_key', lambda: 'synthetic-key')


def response(payload, status=200):
    class Response:
        status_code = status
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def iter_content(self, size): yield json.dumps(payload).encode()
    return Response()


def test_search_uses_header_and_one_page_then_cache(monkeypatch):
    calls = []
    def get(url, **kwargs):
        calls.append((url, kwargs))
        return response({'listings': [{'title': 'Laptop', 'url': 'https://www.avito.ru/test/123',
                                       'price': 30000, 'currency': 'RUB'}], 'credits_used': 5})
    monkeypatch.setattr(apish.requests, 'get', get)
    first = apish.search('Laptop', 'Москва')
    assert first['listings'][0]['draft']['cpu'] == ''
    assert first['listings'][0]['draft']['verified'] is False
    assert first['listings'][0]['draft']['observed_at'] == ''
    assert 'synthetic-key' not in json.dumps(first)
    assert apish.search('Laptop', 'Москва')['local_cached']
    assert len(calls) == 1
    assert calls[0][1]['headers'] == {'x-api-key': 'synthetic-key'}
    assert calls[0][1]['params']['page'] == 1
    assert calls[0][1]['allow_redirects'] is False


@pytest.mark.parametrize('status', [401, 402, 403, 429, 500, 302])
def test_upstream_errors_do_not_expose_secrets(monkeypatch, status):
    monkeypatch.setattr(apish.requests, 'get', lambda *a, **k: response({'error': 'synthetic-key'}, status))
    with pytest.raises(apish.SearchError) as exc:
        apish.search('Laptop', 'Москва')
    assert 'synthetic-key' not in str(exc.value)


def test_missing_key_sends_no_request(monkeypatch):
    monkeypatch.setattr(apish, 'api_key', lambda: '')
    def forbidden(*args, **kwargs): raise AssertionError('No network')
    monkeypatch.setattr(apish.requests, 'get', forbidden)
    with pytest.raises(apish.SearchError, match='APISH_KEY'):
        apish.search('Laptop', 'Москва')


def test_bad_sources_duplicates_and_currency_are_not_prices():
    row = {'url': 'https://www.avito.ru/test/123', 'price': 300, 'currency': 'USD'}
    result = apish.normalize({'listings': [row, row, {'url': 'https://avito.ru.evil.test/123'}]})
    assert len(result['listings']) == 1
    assert result['listings'][0]['price'] is None
    with pytest.raises(apish.SearchError):
        apish.normalize({'other': []})
