"""Bounded, user-triggered API.SH search. No guessed specifications or prices."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
import json
import math
import os
import requests
from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parents[1] / '.env'
ENDPOINT = 'https://api.api.sh/avito/v1/search'
_lock = Lock()
_cache = {}
_last_call = 0.0


class SearchError(Exception):
    pass


def api_key():
    return (os.getenv('APISH_KEY') or dotenv_values(ENV_FILE).get('APISH_KEY') or '').strip()


def clean(value, limit=200):
    return str(value or '')[:limit].strip()


def normalize(payload):
    rows = payload.get('listings')
    if not isinstance(rows, list):
        raise SearchError('Формат ответа API.SH изменился: список объявлений отсутствует. Цена не рассчитана.')
    listings, seen = [], set()
    for row in rows[:50]:
        if not isinstance(row, dict):
            continue
        url = clean(row.get('url'), 2000)
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not (parsed.hostname == 'avito.ru' or (parsed.hostname or '').endswith('.avito.ru')) or parsed.username:
            continue
        identity = (parsed.hostname, parsed.path.rstrip('/'))
        if identity in seen:
            continue
        seen.add(identity)
        price = row.get('price')
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price < 100:
            price = None
        if row.get('currency') != 'RUB':
            price = None
        params = row.get('params')
        if isinstance(params, (dict, list)):
            params = json.dumps(params, ensure_ascii=False)
        location = row.get('location')
        city = clean(row.get('city') or (location if isinstance(location, str) else ''))
        listings.append({'title': clean(row.get('title')), 'url': url, 'price': price,
                         'city': city, 'description': clean(row.get('description'), 6000),
                         'params': clean(params, 4000), 'published': clean(row.get('published')),
                         'draft': {'model': '', 'cpu': '', 'gpu': '', 'ram_gb': '', 'storage_gb': '',
                                   'storage_type': '', 'city': city, 'price': price or '', 'url': url,
                                   'observed_at': '', 'source': 'authorized_import',
                                   'condition': 'unknown', 'verified': False}})
    return {'provider': 'API.SH', 'listings': listings, 'received_at': datetime.now(timezone.utc).isoformat(),
            'provider_fetched_at': clean(payload.get('fetched_at')), 'provider_cached': payload.get('cached') is True,
            'credits_used': payload.get('credits_used') if isinstance(payload.get('credits_used'), (int, float)) else None,
            'local_cached': False,
            'note': 'Объявления получены через сторонний API.SH. Цена — запрос продавца, не сумма сделки. Состояние и комплектацию нужно проверить; дата публикации не является датой проверки.'}


def search(query, city, page=1, *, followup=False):
    global _last_call
    key = api_key()
    if not key:
        raise SearchError('Добавьте APISH_KEY в локальный .env рядом с app.py. Ключ в чат и GitHub не отправляйте.')
    if len(key) > 1024 or any(c.isspace() for c in key):
        raise SearchError('Проверьте формат APISH_KEY: ключ должен быть одной строкой без пробелов.')
    query, city = query.strip(), city.strip()
    if not query or not city:
        raise SearchError('Укажите модель для поиска и город.')
    cache_key = (query.casefold(), city.casefold(), page)
    with _lock:
        cached = _cache.get(cache_key)
        if cached and monotonic() - cached[0] < 900:
            result = deepcopy(cached[1]); result['local_cached'] = True
            result['credits_used'] = 0
            return result
        if not followup and page == 1 and monotonic() - _last_call < 10:
            raise SearchError('Подождите 10 секунд перед новым поиском, чтобы не расходовать лимит повторно.')
        _last_call = monotonic()
        try:
            with requests.get(ENDPOINT, headers={'x-api-key': key},
                              params={'q': query, 'location': city, 'category': 'noutbuki',
                                      'condition': 'used', 'page': page},
                              timeout=(10, 90), allow_redirects=False, stream=True) as response:
                errors = {401: 'Ключ API.SH не принят.', 403: 'У ключа нет доступа к поиску Авито.',
                          402: 'Лимит или баланс API.SH исчерпан. Автоматическая оплата не выполняется.',
                          429: 'API.SH временно ограничил запросы. Повторите позже.',
                          404: 'API.SH не нашёл результатов. Попробуйте другое название модели.'}
                if response.status_code != 200:
                    raise SearchError(errors.get(response.status_code, 'API.SH не выполнил поиск. Повторите позже.'))
                chunks, size = [], 0
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > 4_000_000:
                        raise SearchError('Ответ API.SH слишком большой. Уточните поисковый запрос.')
                    chunks.append(chunk)
                payload = json.loads(b''.join(chunks))
                if not isinstance(payload, dict) or payload.get('success') is False:
                    raise SearchError('API.SH сообщил об ошибке поиска. Объявления не получены.')
                result = normalize(payload)
        except requests.Timeout:
            raise SearchError('API.SH не ответил вовремя. Повторите поиск позже.') from None
        except requests.exceptions.SSLError:
            raise SearchError('Не удалось проверить сертификат API.SH. Проверьте дату компьютера и подключение.') from None
        except requests.ConnectionError:
            raise SearchError('Нет соединения с API.SH. Проверьте сеть или используйте ручные аналоги.') from None
        except (requests.RequestException, ValueError, RecursionError):
            # Never include upstream error bodies, headers, URLs or the key.
            raise SearchError('Ответ API.SH повреждён или имеет неожиданный формат. Повторите позже.') from None
        if len(_cache) >= 16:
            _cache.pop(next(iter(_cache)))
        _cache[cache_key] = (monotonic(), deepcopy(result))
        return result


_detail_cache = {}


def listing(item_id):
    """Return a limited subset of seller data, never raw contact details."""
    with _lock:
        hit = _detail_cache.get(item_id)
        if hit and monotonic() - hit[0] < 900:
            return dict(hit[1], credits_used=0)
        try:
            with requests.get('https://api.api.sh/avito/v1/listing',
                              headers={'x-api-key': api_key()}, params={'id': item_id},
                              stream=True, timeout=(5, 20), allow_redirects=False) as response:
                if response.status_code == 404:
                    return {'closed': True, 'credits_used': 5}
                if response.status_code != 200:
                    return None
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body.extend(chunk)
                    if len(body) > 4000000:
                        return None
                data = json.loads(body)
                if not isinstance(data, dict) or str(data.get('id')) != item_id:
                    return None
                result = {k: data.get(k) for k in ('closed','price','currency','credits_used','cached')}
                images = data.get('images')
                if isinstance(images, list) and images and isinstance(images[0], str):
                    result['cover'] = images[0][:2048]
                    result['images'] = [x[:2048] for x in images[:8] if isinstance(x,str)]
                result.update(description=clean(data.get('description'), 20000),
                              params=clean(data.get('params'), 5000))
        except (requests.RequestException, ValueError, RecursionError):
            return None
        if len(_detail_cache) >= 48:
            _detail_cache.pop(next(iter(_detail_cache)))
        _detail_cache[item_id] = (monotonic(), result)
        return result
