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


def test_report_without_evidence_does_not_invent_price():
    response = client.post('/valuation/report', json={'device': DEVICE})
    assert response.status_code == 200
    result = response.json()
    assert result['report']['pricing']['range'] is None
    assert result['report']['vision'] is None
    assert 'недостаточно аналогов' in result['report']['advertisement']
    assert 'Прямое получение данных Авито не выполнялось' in result['markdown']


def test_unconfirmed_photo_score_cannot_enter_report():
    response = client.post('/valuation/report', json={'device': DEVICE, 'photo_score': 3})
    assert response.status_code == 400


def test_confirmed_photo_and_condition_affect_report_with_evidence():
    from datetime import date
    # Synthetic test fixture, never a fetched Avito listing.
    offer = dict(**DEVICE, price=20000, url='https://example.org/synthetic-test',
                 observed_at=date.today().isoformat(), source='authorized_import', verified=True)
    response = client.post('/valuation/report', json={
        'device': DEVICE, 'comparables': [offer], 'photo_score': 3, 'photo_confirmed': True,
        'cosmetic': 'moderate', 'battery_wear': 20, 'smart_risk': 'ok', 'defects': 'Скол крышки'})
    assert response.status_code == 200
    result = response.json()['report']
    assert result['pricing']['range']['recommended'] == 16490
    assert result['vision']['score'] == 3
    assert result['confirmed_condition']['cosmetic'] == 'moderate'
    assert 'Скол крышки' in result['advertisement']
    assert len(result['pricing']['accepted']) == 1


def test_unverified_offer_does_not_produce_report_price():
    from datetime import date
    offer = dict(**DEVICE, price=20000, url='https://example.org/synthetic-test',
                 observed_at=date.today().isoformat(), source='authorized_import', verified=False)
    result = client.post('/valuation/report', json={'device': DEVICE, 'comparables': [offer]}).json()
    assert result['report']['pricing']['range'] is None
    assert len(result['report']['pricing']['rejected']) == 1


def test_photo_score_is_an_integer_on_original_scale():
    for score in [0, 6, 3.5, True]:
        assert client.post('/valuation/report', json={
            'device': DEVICE, 'photo_score': score, 'photo_confirmed': True}).status_code == 422


def test_valuation_page_and_empty_template_available():
    assert client.get('/valuation').status_code == 200
    template = client.get('/valuation/template')
    assert template.status_code == 200
    assert len(template.text.strip().splitlines()) == 1
