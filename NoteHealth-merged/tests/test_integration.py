from fastapi import FastAPI
from fastapi.testclient import TestClient
from integration import router

api = FastAPI()
api.include_router(router)
client = TestClient(api)
DEVICE = dict(model='Test', cpu='Test CPU', ram_gb=8, storage_gb=256,
              storage_type='SSD', gpu='Test GPU', city='Test city')


def test_missing_market_data_has_no_price():
    response = client.post('/valuation/estimate', json={'device': DEVICE})
    assert response.status_code == 200
    assert response.json()['range'] is None


def test_invalid_condition_rejected():
    response = client.post('/valuation/estimate', json={'device': DEVICE, 'cosmetic': 'perfect'})
    assert response.status_code == 400


def test_invalid_device_rejected():
    assert client.post('/valuation/estimate', json={'device': {}}).status_code == 400


def test_bad_csv_rejected():
    response = client.post('/valuation/import-csv', files={'file': ('bad.csv', b'x,y\n1,2', 'text/csv')})
    assert response.status_code == 400


def test_inventory_does_not_run_benchmarks(monkeypatch):
    import integration
    seen = []
    def fake(include_smart):
        seen.append(include_smart)
        return {'batteries': [], 'smart': [], 'warnings': ['unavailable']}
    monkeypatch.setattr(integration, 'collect', fake)
    assert client.post('/hardware/inventory').status_code == 200
    assert seen == [False]
