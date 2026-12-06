"""No scraping. Imported user-verified evidence and optional search leads."""
import csv
import io
import os
import re
from urllib.parse import urlencode, urlsplit, urlunsplit
import requests
from .models import Comparable


COLUMNS = ['model', 'cpu', 'ram_gb', 'storage_gb', 'storage_type', 'gpu', 'city',
           'price', 'url', 'observed_at', 'source', 'condition', 'verified']


def import_csv(data: bytes):
    if len(data) > 2_000_000:
        raise ValueError('CSV больше 2 МБ')
    text = data.decode('utf-8-sig')
    if not text.strip(): raise ValueError('CSV пуст')
    delimiter = ';' if ';' in text.splitlines()[0] else ','
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames or set(reader.fieldnames) != set(COLUMNS):
        raise ValueError('Столбцы CSV должны совпадать с шаблоном')
    result = []
    for i, row in enumerate(reader, 2):
        if i > 1001:
            raise ValueError('Не более 1000 аналогов')
        try:
            flag = str(row['verified']).strip().lower()
            if flag not in ('true', 'false', '1', '0'):
                raise ValueError('verified: true/false или 1/0')
            row['verified'] = flag in ('true', '1')
            result.append(Comparable(**row))
        except (ValueError, TypeError) as exc:
            raise ValueError(f'Строка {i}: {exc}') from None
    return result


def canonical_url(url):
    p = urlsplit(url)
    host = p.hostname or ''
    if host == 'avito.ru' or host.endswith('.avito.ru'):
        match = re.search(r'(?:_|/)(\d{6,})/?$', p.path)
        if match:
            return 'avito:item:' + match.group(1)
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), '', ''))


def avito_search_url(query):
    return 'https://www.avito.ru/all/noutbuki?' + urlencode({'q': query})


def search_leads(query, session=None):
    key = os.getenv('BRAVE_SEARCH_API_KEY')
    if not key:
        raise ValueError('Поиск недоступен: задайте BRAVE_SEARCH_API_KEY; используйте CSV или ручной ввод.')
    session = session or requests.Session()
    try:
        response = session.get('https://api.search.brave.com/res/v1/web/search',
            headers={'X-Subscription-Token': key, 'Accept': 'application/json'},
            params={'q': f'site:avito.ru {query}', 'count': 10, 'search_lang': 'ru'}, timeout=20)
        response.raise_for_status()
        payload = response.json()
        if 'error' in payload:
            raise ValueError('Поисковый сервис вернул ошибку')
        return [{'title': str(x.get('title', '')), 'url': x.get('url', ''),
                 'snippet': str(x.get('description', ''))} for x in payload.get('web', {}).get('results', [])
                if urlsplit(x.get('url', '')).scheme in ('https', 'http') and
                (urlsplit(x.get('url', '')).hostname == 'avito.ru' or
                 (urlsplit(x.get('url', '')).hostname or '').endswith('.avito.ru'))]
    except (requests.RequestException, ValueError):
        raise ValueError('Сетевой поиск не выполнен. Проверьте доступ/квоту; используйте CSV. Данные не получены.') from None
