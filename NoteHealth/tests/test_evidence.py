from datetime import date
import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
import integration
from laptop_eval.evidence import EvidenceStore

DEVICE = dict(model='Synthetic Test',cpu='Test CPU',ram_gb=8,storage_gb=256,
              storage_type='SSD',gpu='Test GPU',city='Test City')


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(integration, 'evidence_store', EvidenceStore())
    api = FastAPI()
    api.include_router(integration.router)
    with TestClient(api) as client:
        yield client


def battery_snapshot(client):
    xml='<BatteryReport><Battery><DesignCapacity>50000</DesignCapacity><FullChargeCapacity>40000</FullChargeCapacity></Battery></BatteryReport>'
    return client.post('/hardware/import-battery',files={'file':('synthetic.xml',xml)}).json()


def test_snapshot_is_immutable_and_bounded():
    store = EvidenceStore(limit=2)
    source={'batteries':[{'wear_percent':20}]}
    first=store.put(source)
    source['batteries'][0]['wear_percent']=0
    first['batteries'][0]['wear_percent']=1
    assert store.get(first['diagnostic_id'])['batteries'][0]['wear_percent']==20
    store.put({});store.put({})
    with pytest.raises(KeyError):store.get(first['diagnostic_id'])


def test_expiration_without_sleep():
    now=[0]
    store=EvidenceStore(ttl_seconds=10,clock=lambda:now[0])
    key=store.put({})['diagnostic_id']
    now[0]=10
    with pytest.raises(KeyError):store.get(key)


def test_report_contains_original_diagnostics_and_import_provenance(client):
    data=battery_snapshot(client)
    response=client.post('/valuation/report',json={'device':DEVICE,'battery_wear':20,'diagnostic_id':data['diagnostic_id']})
    assert response.status_code==200
    report=response.json()['report']
    assert report['diagnostics']['batteries'][0]['wear_percent']==20
    assert report['diagnostics']['origin']=='imported_batteryreport'
    assert report['diagnostics']['collected_at'] is None
    assert 'импортированный' in report['diagnostic_provenance']
    assert 'актуальность' in report['advertisement']
    assert 'powercfg batteryreport' in response.json()['markdown']


def test_changed_reading_requires_reason_and_keeps_original(client):
    data=battery_snapshot(client)
    request={'device':DEVICE,'battery_wear':0,'diagnostic_id':data['diagnostic_id']}
    assert client.post('/valuation/report',json=request).status_code==400
    request['diagnostic_override_reason']='Батарея заменена после измерения; новая ёмкость введена владельцем'
    response=client.post('/valuation/report',json=request)
    assert response.status_code==200
    report=response.json()['report']
    assert report['diagnostics']['batteries'][0]['wear_percent']==20
    assert report['confirmed_condition']['battery_wear']==0
    assert report['diagnostics']['valuation_comparison']==[{'field':'battery_wear','measured':20.0,'declared':0.0}]
    assert 'Отличия от диагностики' in report['advertisement']
    original=client.get('/hardware/evidence/'+data['diagnostic_id']).json()
    assert 'override_reason' not in original


def test_critical_smart_override_remains_visible_in_advertisement(client):
    data=client.post('/hardware/import-smart',files={'file':('synthetic.json',json.dumps({'smart_status':{'passed':False}}))}).json()
    request={'device':DEVICE,'smart_risk':'ok','diagnostic_id':data['diagnostic_id']}
    assert client.post('/valuation/report',json=request).status_code==400
    request['diagnostic_override_reason']='Накопитель заменён; требуется повторная проверка'
    report=client.post('/valuation/report',json=request).json()['report']
    assert 'critical' in report['advertisement']
    assert report['diagnostics']['smart'][0]['risk']=='critical'
    assert any('Сохраните важные данные' in w for w in report['pricing']['warnings'])


def test_expired_evidence_not_silently_dropped(client):
    response=client.post('/valuation/report',json={'device':DEVICE,'diagnostic_id':'a'*32})
    assert response.status_code==404
    assert client.get('/hardware/evidence/'+'a'*32).status_code==404


def test_local_source_and_conflicting_model(client,monkeypatch):
    monkeypatch.setattr(integration,'collect',lambda include_smart:{
        'model':'Another laptop','cpu':'Test CPU','collected_at':'2026-12-07T10:00:00+00:00',
        'assessment':{'valuation_inputs':{'battery_wear':None,'smart_risk':'unknown'}},'warnings':['Synthetic test warning']})
    data=client.post('/hardware/inventory').json()
    request={'device':DEVICE,'diagnostic_id':data['diagnostic_id']}
    assert client.post('/valuation/report',json=request).status_code==400
    request['device']={**DEVICE,'model':'Another laptop'}
    report=client.post('/valuation/report',json=request).json()['report']
    assert report['diagnostics']['origin']=='local_system_probe'
    assert '2026-12-07T10:00' in report['diagnostic_provenance']
    assert 'Приложена локальная диагностика' not in report['advertisement']
    assert '2026-12-07T10:00' not in report['advertisement']


def test_price_uses_declared_condition_but_retains_evidence(client):
    data=battery_snapshot(client)
    offer={**DEVICE,'price':20000,'source':'authorized_import','verified':True,
           'observed_at':date.today().isoformat(),'url':'https://example.org/synthetic'}
    request={'device':DEVICE,'comparables':[offer],'battery_wear':20,'smart_risk':'ok',
             'cosmetic':'good','diagnostic_id':data['diagnostic_id']}
    report=client.post('/valuation/report',json=request).json()['report']
    assert report['pricing']['range']['recommended']==19400
    assert report['diagnostics']['batteries'][0]['wear_percent']==20
