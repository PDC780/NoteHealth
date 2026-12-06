"""Synthetic local catalog and offers. No live marketplace requests."""
import hashlib
import sqlite3
from datetime import date
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
import integration
from laptop_eval.catalog_market import catalog_candidates, prepare_comparables
from laptop_eval.market import import_csv, canonical_url
from laptop_eval.models import Comparable, Device
from laptop_eval.pricing import estimate

TODAY=date(2026,12,7)
OFFER=dict(model='Synthetic Test',cpu='CPU',gpu='GPU',ram_gb=8,storage_gb=256,
           storage_type='SSD',city='City',price=20000,url='https://example.org/synthetic',
           observed_at='2026-12-07',source='authorized_import',condition='working_good',verified=True)


@pytest.fixture
def catalog_file(tmp_path):
    path=tmp_path/'laptops.db'
    fields='laptop_id brand model cpu gpu ram_gb storage_gb storage city price_rub source collected review platform listing_status'.split()
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE laptops ('+', '.join(f+' TEXT' for f in fields)+')')
        db.execute('INSERT INTO laptops VALUES ('+','.join('?' for _ in fields)+')',
                   ['SYNTHETIC','Test','Laptop','CPU','GPU','8','256','SSD','City','20000',
                    'https://example.org/synthetic','2026-12-07','verified','Fixture','Продано'])
    return path


def test_catalog_is_read_only_and_never_promotes_old_evidence(catalog_file):
    before=hashlib.sha256(catalog_file.read_bytes()).digest()
    result=catalog_candidates(catalog_file,'test laptop')
    assert result['total_records']==result['matched']==1
    lead=result['candidates'][0]
    assert lead['draft']['observed_at']==''
    assert lead['draft']['verified'] is False
    assert lead['draft']['condition']=='unknown'
    assert lead['eligible_for_pricing'] is False
    assert lead['catalog_listing_status']=='Продано'
    assert result['network_requests']==0
    assert hashlib.sha256(catalog_file.read_bytes()).digest()==before


def test_query_is_plain_text_and_missing_db_not_created(catalog_file,tmp_path):
    assert catalog_candidates(catalog_file,"' OR 1=1 --")['matched']==0
    missing=tmp_path/'missing.db'
    with pytest.raises(sqlite3.OperationalError):catalog_candidates(missing)
    assert not missing.exists()


@pytest.mark.parametrize('change', [
    {'verified':False},{'condition':'unknown'},{'source':'demo'},
    {'observed_at':'2026-01-01'},{'observed_at':'2026-12-08'},{'observed_at':''},
    {'cpu':''},{'price':None}])
def test_prepare_refuses_incomplete_or_unreviewed(change):
    result=prepare_comparables([{**OFFER,**change}],today=TODAY)
    assert result['ready'] is False
    assert result['csv'] is None
    assert result['errors'][0]['row']==1


def test_export_roundtrip_and_no_partial_success():
    ready=prepare_comparables([OFFER],today=TODAY)
    assert ready['ready']
    assert import_csv(ready['csv'].encode('utf-8'))[0].to_dict()==ready['comparables'][0]
    failed=prepare_comparables([OFFER,{**OFFER,'price':0}],today=TODAY)
    assert failed['comparables']==[] and failed['csv'] is None
    assert failed['errors'][0]['row']==2


def test_avito_duplicate_by_item_id_across_mobile_hosts_and_slug():
    # Synthetic URLs only; they are not fetched or asserted to be listings.
    urls=['https://www.avito.ru/city/noutbuki/test_123456789?utm_source=x',
          'http://m.avito.ru/other/noutbuki/renamed_123456789/']
    assert canonical_url(urls[0])==canonical_url(urls[1])
    offers=[{**OFFER,'source':'avito_manual','url':url} for url in urls]
    assert prepare_comparables(offers,today=TODAY)['errors'][0]['row']==2
    device=Device(**{k:OFFER[k] for k in ('model','cpu','ram_gb','storage_gb','storage_type','gpu','city')})
    price=estimate(device,[Comparable(**o) for o in offers],today=TODAY)
    assert len(price['accepted'])==1
    assert 'Повтор ссылки' in price['rejected'][0]['reasons']


def test_lookalike_domain_is_not_same_avito_listing():
    assert canonical_url('https://avito.ru.evil.example/test_123456789')!=canonical_url('https://avito.ru/test_123456789')


def test_api_limits_and_missing_catalog(monkeypatch,tmp_path):
    monkeypatch.setattr(integration,'ROOT',tmp_path)
    api=FastAPI();api.include_router(integration.router)
    with TestClient(api) as client:
        assert client.get('/market/catalog').status_code==503
        assert client.get('/market/catalog?limit=1000').status_code==422
        assert client.post('/market/prepare',json={'comparables':[]}).status_code==422
        response=client.post('/market/prepare',json={'comparables':[{**OFFER,'observed_at':date.today().isoformat()}]})
        assert response.status_code==200 and response.json()['ready']
