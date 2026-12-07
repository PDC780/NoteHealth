import json
import pytest
from laptop_eval.price_agent import advise


@pytest.fixture
def pricing():
    return {'range':{'low':15000,'high':25000,'recommended':20000},'factors':{'total':1},
            'accepted':[{'price':20000,'adjusted_price':20000,'ram_gb':8,'storage_gb':256,
                         'observed_at':'2026-12-07','url':f'https://example.org/{i}'} for i in range(3)]}


def fake_server(monkeypatch, content):
    import laptop_eval.price_agent as module
    monkeypatch.setenv('NOTEHEALTH_PRICE_MODEL','synthetic-test-model')
    class Response:
        status_code=200
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def iter_content(self,size):
            yield json.dumps({'done':True,'message':{'content':json.dumps(content)}}).encode()
    class Session:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def post(self,url,**kwargs):
            assert self.trust_env is False
            assert kwargs['allow_redirects'] is False
            assert 'example.org' not in json.dumps(kwargs['json'])
            return Response()
    monkeypatch.setattr(module.requests,'Session',Session)


def test_valid_advice_keeps_formula_unchanged(monkeypatch,pricing):
    fake_server(monkeypatch,{'decision':'recommend','recommended_price':21000,
                            'evidence_ids':['A1','A2','A3'],'reason_codes':['asking_prices']})
    result=advise(pricing,True)
    assert result['applied'] and result['recommended_price']==21000
    assert pricing['range']['recommended']==20000
    assert len(result['evidence'])==3


@pytest.mark.parametrize('change',[{'recommended_price':999999},{'recommended_price':True},
    {'evidence_ids':['A1','A2','FAKE']},{'evidence_ids':['A1','A1','A2']},
    {'reason_codes':['invented_sales']},{'reason_codes':[]},{'extra':'untrusted'}])
def test_invalid_advice_falls_back(monkeypatch,pricing,change):
    fake_server(monkeypatch,{'decision':'recommend','recommended_price':20000,
        'evidence_ids':['A1','A2','A3'],'reason_codes':['asking_prices'],**change})
    assert advise(pricing,True)['status']=='invalid_response'


def test_no_model_or_no_evidence(monkeypatch,pricing):
    monkeypatch.delenv('NOTEHEALTH_PRICE_MODEL',raising=False)
    assert advise(pricing,True)['status']=='not_configured'
    assert advise(pricing)['status']=='not_requested'
    pricing['accepted']=[]
    assert advise(pricing,True)['status']=='insufficient_data'


def test_remote_endpoint_rejected(monkeypatch,pricing):
    monkeypatch.setenv('NOTEHEALTH_OLLAMA_URL','https://example.org')
    assert advise(pricing,True)['status']=='not_configured'


def test_unavailable_model(monkeypatch,pricing):
    import laptop_eval.price_agent as module
    fake_server(monkeypatch,{})
    def fail(*args,**kwargs):raise module.requests.ConnectionError()
    monkeypatch.setattr(module.requests.Session,'post',fail)
    assert advise(pricing,True)['status']=='unavailable'
