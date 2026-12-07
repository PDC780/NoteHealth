import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from integration import router

app=FastAPI();app.include_router(router)
client=TestClient(app)
DRAFT={'format':'notehealth-draft','version':1,'device':{'model':'Partially entered'}}


def test_incomplete_draft_roundtrip():
    saved=client.post('/valuation/draft/validate',json=DRAFT)
    assert saved.status_code==200
    loaded=client.post('/valuation/draft/import',files={'file':('draft.json',json.dumps(saved.json()))})
    assert loaded.status_code==200
    assert loaded.json()==saved.json()
    assert loaded.json()['device']['cpu']==''
    assert 'diagnostic_id' not in loaded.json()


@pytest.mark.parametrize('change',[{'version':2},{'diagnostic_id':'a'*32},{'photo_score':5},
    {'confirmed':True},{'price':10000},{'battery_wear':101},{'smart_risk':'perfect'},
    {'device':{'ram_gb':'NaN'}},{'comparables':[{}]}])
def test_untrusted_or_invalid_fields_rejected(change):
    response=client.post('/valuation/draft/import',files={'file':('bad.json',json.dumps({**DRAFT,**change}))})
    assert response.status_code==400


@pytest.mark.parametrize('content',[b'null',b'[]',b'not-json',b'x'*2_000_001],ids=['null','array','syntax','size'])
def test_wrong_file_rejected(content):
    assert client.post('/valuation/draft/import',files={'file':('bad.json',content)}).status_code==400


def test_offer_dates_are_preserved_not_refreshed():
    offer=dict(model='Test',cpu='CPU',gpu='GPU',city='City',ram_gb=8,storage_gb=256,storage_type='SSD',
               price=20000,url='https://example.org/synthetic',observed_at='2020-01-01',source='authorized_import',verified=True)
    response=client.post('/valuation/draft/validate',json={**DRAFT,'comparables':[offer]})
    assert response.status_code==200
    assert response.json()['comparables'][0]['observed_at']=='2020-01-01'
