from copy import deepcopy
from datetime import datetime, timezone
import pytest
from laptop_eval.automatic_market import analyze, capacities, gpu_id, cpu_id, query_for
from laptop_eval.models import Device


DEVICE = Device('Brand X17A','AMD Ryzen 7 7435H',15.7,1024,'SSD','NVIDIA RTX 3050 Laptop GPU','Санкт-Петербург')


def snapshot():
    return {'received_at':datetime.now(timezone.utc).isoformat(),'listings':[
        {'title':f'Brand X17A предложение {i}', 'url':f'https://www.avito.ru/sankt-peterburg/noutbuki/test_{i}',
         'price':p,'city':'Санкт-Петербург','description':f'Ryzen 7 7435H RTX 3050 16 GB RAM SSD 512 GB. Комплект {i}', 'params':''}
        for i,p in enumerate([40000,50000,60000]) ]}


def test_auto_estimate_is_not_owner_verified_and_unknown_cosmetics():
    result = analyze(DEVICE,snapshot(),30,'ok','unknown')
    assert result['sample_size'] == 3
    assert result['range']['recommended'] == round(50000*1.06*(1-.15*.3))
    assert result['uncertainty'] >= .35
    assert all(not a['verified'] for a in result['accepted'])
    assert result['accepted'][0]['ram_gb'] == 16


@pytest.mark.parametrize('bad', ['на запчасти','не включается','под восстановление','первый взнос','рассрочка'])
def test_bad_offers_are_not_baseline(bad):
    data = snapshot();data['listings'][0]['description'] += ' '+bad
    result = analyze(DEVICE,data)
    assert result['sample_size'] == 2
    assert len(result['rejected']) == 1


def test_wrong_city_gpu_cpu_duplicate_and_missing_specs():
    data=snapshot();data['listings'][0]['city']='Москва'
    assert len(analyze(DEVICE,data)['accepted']) == 2
    assert len(analyze(DEVICE,data,nationwide=True)['accepted']) == 3
    data=snapshot();data['listings'][0]['description']=data['listings'][0]['description'].replace('7435H','7435HS')
    assert len(analyze(DEVICE,data)['accepted']) == 2
    data=snapshot();data['listings'][0]['description']=data['listings'][0]['description'].replace('3050','3050 Ti')
    assert len(analyze(DEVICE,data)['accepted']) == 2
    data=snapshot();data['listings'].append(deepcopy(data['listings'][0]))
    assert len(analyze(DEVICE,data)['accepted']) == 3
    data=snapshot();data['listings'][0]['description']='Ryzen 7 7435H RTX 3050'
    result=analyze(DEVICE,data)
    assert result['accepted'][0]['ram_gb'] is None
    assert result['accepted'][0]['storage_gb'] is None


def test_parsers_do_not_confuse_video_memory_and_ram():
    assert capacities('RTX 3050 4 GB GDDR6')[0] is None
    assert capacities('16/512 SSD') == (16,512,'SSD')
    assert capacities('RAM 16 GB SSD 1 TB') == (16,1024,'SSD')
    assert gpu_id('RTX 3050 Ti') != gpu_id('RTX 3050')
    assert cpu_id('7435HS') != cpu_id('7435H')
    assert 'x17a' in query_for(DEVICE).lower()


def test_without_photos_server_ignores_stale_photo_and_uses_automatic_source(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from dataclasses import asdict
    from integration import router
    from laptop_eval import automatic_market
    monkeypatch.setattr(automatic_market.apish,'search',lambda *a,**k:snapshot())
    app=FastAPI();app.include_router(router)
    result=TestClient(app).post('/valuation/report',json={'device':asdict(DEVICE),'automatic_market':True,
        'without_photos':True,'cosmetic':'severe','photo_score':1,'photo_confirmed':False})
    assert result.status_code == 200
    report=result.json()['report']
    assert report['vision'] is None
    assert report['confirmed_condition']['cosmetic'] == 'unknown'
    assert report['pricing']['market_origin'] == 'apish_automatic'
    assert 'пользователем аналоги не проверены' in report['market_provenance']


def test_health_not_charge_and_no_double_discount():
    from laptop_eval.automatic_market import battery_health
    assert battery_health('Заряд батареи 100%') is None
    assert battery_health('Износ АКБ 31,71%') == pytest.approx(68.29)
    data = snapshot()
    for row in data['listings']:
        row['description'] += ' Остаточная ёмкость батареи 70%'
    assert analyze(DEVICE,data,30,'ok','good')['range']['recommended'] == 53000
    data['listings'][0]['description'] += ''
    data['listings'][0]['description'] = data['listings'][0]['description'].replace('70%', '100%')
    assert len(analyze(DEVICE,data,30)['accepted']) == 2


def test_usb_without_smart_does_not_replace_internal_reading():
    from laptop_eval.diagnostics import internal_smart
    records=[{'model':'SSD','risk':'ok'}, {'model':None,'risk':'unknown'}]
    assert internal_smart([{'model':'SSD'}],records)==records[:1]
    assert not internal_smart([{'model':'different'}],records)


def test_full_cards_prefer_similar_battery(monkeypatch):
    from laptop_eval import automatic_market as market
    data = snapshot()
    for i, row in enumerate(data['listings']):
        row['url'] += '123456'
    monkeypatch.setattr(market.apish, 'search', lambda *args: deepcopy(data))
    def card(key):
        text = ['АКБ: 100%', 'Износ аккумулятора — 32%', 'Заряд батареи 100%'][int(key[0])]
        return dict(description='7435H RTX 3050 '+text, credits_used=5)
    monkeypatch.setattr(market.apish, 'listing', card)
    result = market.automatic_estimate(DEVICE,32,'ok','moderate')
    assert result['sample_size'] == 1
    assert result['accepted'][0]['battery_health'] == 68
    assert result['range']['recommended'] == 42500
    monkeypatch.setattr(market.apish, 'listing', lambda key: None)
    assert market.automatic_estimate(DEVICE,32)['range'] is None
