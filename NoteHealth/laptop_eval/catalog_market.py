"""Read-only catalog leads. Catalog collection dates are not price verification dates."""
from collections import Counter
from contextlib import closing
from datetime import date
import csv
import io
import sqlite3
from urllib.parse import urlsplit
from .market import COLUMNS, canonical_url
from .models import Comparable, norm


def safe_source(value):
    try:
        parts = urlsplit(value or '')
        if parts.scheme in ('http', 'https') and parts.hostname and not parts.username and not parts.password:
            return value
    except ValueError:
        pass
    return ''


def catalog_candidates(path, query='', limit=20):
    # Never call catalog.connect(): a market query must not create or modify a DB.
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        total = db.execute('SELECT count(*) FROM laptops').fetchone()[0]
        rows = [dict(r) for r in db.execute('SELECT laptop_id,brand,model,cpu,gpu,ram_gb,storage_gb,storage,city,price_rub,source,collected,review,platform,listing_status FROM laptops ORDER BY laptop_id LIMIT 10000')]
    terms = norm(query).split()
    candidates = []
    for r in rows:
        searchable = norm(' '.join(str(r[k] or '') for k in ('brand','model','cpu','city','platform')))
        if not all(t in searchable for t in terms):
            continue
        model = str(r['model'] or '').strip()
        brand = str(r['brand'] or '').strip()
        if brand and not norm(model).startswith(norm(brand)):
            model = (brand+' '+model).strip()
        url = safe_source(r['source'])
        host = urlsplit(url).hostname or ''
        draft = {k: r.get(k) or '' for k in ('cpu','gpu','ram_gb','storage_gb','city')}
        draft.update(model=model, storage_type={'ssd':'SSD','hdd':'HDD','mixed':'Mixed'}.get(norm(r['storage']), ''),
                     price=r['price_rub'] or '', url=url, observed_at='',
                     source='avito_manual' if host == 'avito.ru' or host.endswith('.avito.ru') else 'authorized_import',
                     condition='unknown', verified=False)
        missing = [k for k in ('model','cpu','gpu','ram_gb','storage_gb','storage_type','city','price','url') if not draft[k]]
        candidates.append({'catalog_id':r['laptop_id'], 'draft':draft,
                           'catalog_collected_at':r['collected'], 'catalog_listing_status':r['listing_status'],
                           'platform':r['platform'], 'missing_fields':missing,
                           'eligible_for_pricing':False,
                           'note':'Историческая карточка. Перепроверьте цену, активность, комплектацию и состояние; дата сбора не является датой проверки цены.'})
    return {'origin':'local_catalog', 'network_requests':0, 'total_records':total,
            'inspected_records':len(rows), 'platforms':dict(Counter(r['platform'] or 'Не указана' for r in rows)),
            'pending_review':sum(r['review'] != 'verified' for r in rows),
            'matched':len(candidates), 'candidates':candidates[:limit],
            'warnings':['Каталог не подтверждает текущие цены. Ни одна карточка не допущена к оценке автоматически.'] +
                       (['Аудит ограничен первыми 10000 карточками.'] if total > len(rows) else [])}


def prepare_comparables(rows, today=None):
    """Export only explicitly reviewed offers; do not silently repair missing evidence."""
    today = today or date.today()
    accepted, errors, seen = [], [], set()
    for index, row in enumerate(rows, 1):
        try:
            item = Comparable(**row)
            if not item.verified or item.source == 'demo' or item.condition != 'working_good':
                raise ValueError('Подтвердите активное предложение и хорошее рабочее состояние; demo не допускается')
            age = (today-date.fromisoformat(item.observed_at)).days
            if not 0 <= age <= 60:
                raise ValueError('Дата проверки цены должна быть в последних 60 днях, не в будущем')
            key = canonical_url(item.url)
            if key in seen:
                raise ValueError('Повтор объявления: оставьте одну проверенную запись')
            seen.add(key)
            accepted.append(item.to_dict())
        except (ValueError, TypeError) as exc:
            errors.append({'row':index, 'message':str(exc)})
    if errors:
        return {'ready':False, 'errors':errors, 'csv':None, 'comparables':[]}
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(accepted)
    return {'ready':True, 'errors':[], 'csv':output.getvalue(), 'comparables':accepted,
            'provenance':'Сведения подтверждены пользователем. Источники программой не запрашивались.'}
