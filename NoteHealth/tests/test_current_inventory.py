from fastapi import FastAPI
from fastapi.testclient import TestClient
import integration
from laptop_eval.evidence import EvidenceStore


def test_current_probe_shared_refreshed_expired_and_not_imported(monkeypatch):
    calls = []
    now = [1000]
    store = EvidenceStore()
    monkeypatch.setattr(integration, 'evidence_store', store)
    monkeypatch.setattr(integration, 'current_id', None)
    monkeypatch.setattr(integration, 'current_collected', 0)
    monkeypatch.setattr(integration, 'monotonic', lambda: now[0])
    def collect(include_smart):
        calls.append(include_smart)
        return {'model': 'Test laptop', 'batteries': [], 'smart': []}
    monkeypatch.setattr(integration, 'collect', collect)
    app = FastAPI()
    app.include_router(integration.router)
    client = TestClient(app)
    first = client.get('/hardware/current').json()
    store.put({'origin': 'imported_battery'})
    assert client.get('/hardware/current').json() == first
    assert calls == [True]
    refreshed = client.get('/hardware/current?refresh=true').json()
    assert refreshed['diagnostic_id'] != first['diagnostic_id']
    assert refreshed['origin'] == 'local_system_probe'
    now[0] += 601
    expired = client.get('/hardware/current').json()
    assert expired['diagnostic_id'] != refreshed['diagnostic_id']
    store.entries.clear()
    assert client.get('/hardware/current').json()['diagnostic_id'] != expired['diagnostic_id']
    assert calls == [True] * 4


def test_unfinished_draft_can_keep_storage_unknown():
    from laptop_eval.drafts import ValuationDraft
    draft = ValuationDraft.model_validate({'format': 'notehealth-draft', 'version': 1,
                                          'device': {'storage_type': ''}})
    assert draft.device.storage_type == ''
