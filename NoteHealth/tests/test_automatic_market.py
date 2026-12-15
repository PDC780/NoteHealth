from copy import deepcopy
from datetime import datetime, timezone
import pytest
from laptop_eval.automatic_market import analyze, capacities, gpu_id, cpu_id, query_for
from laptop_eval.models import Device


DEVICE = Device('Brand X17A','AMD Ryzen 7 7435H',15.7,1024,'SSD','NVIDIA RTX 3050 Laptop GPU','Санкт-Петербург')


@pytest.fixture(autouse=True)
def isolated_market_cache(monkeypatch, tmp_path):
    from laptop_eval import automatic_market
    monkeypatch.setattr(automatic_market, 'CACHE', tmp_path)


def snapshot():
    return {'received_at':datetime.now(timezone.utc).isoformat(),'listings':[
        {'title':f'Brand X17A предложение {i}', 'url':f'https://www.avito.ru/sankt-peterburg/noutbuki/test_{i}',
         'price':p,'city':'Санкт-Петербург','description':f'Ryzen 7 7435H RTX 3050 16 GB RAM SSD 512 GB. Комплект {i}', 'params':''}
        for i,p in enumerate([40000,50000,60000]) ]}


def test_auto_estimate_is_not_owner_verified_and_unknown_cosmetics():
    result = analyze(DEVICE,snapshot(),30,'ok','unknown')
    assert result['sample_size'] == 3
    assert result['range']['recommended'] == round(50000*1.06*(1-.15*.3))
    assert result['range']['low'] == round(40000*1.06*.955)
    assert result['range']['high'] == round(60000*1.06*.955)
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
    result = analyze(DEVICE,data,30)
    assert len(result['accepted']) == 2
    assert [a['battery_health'] for a in result['alternatives']] == [100]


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
    monkeypatch.setattr(market.apish, 'search', lambda *args,**kwargs: deepcopy(data))
    def card(key):
        text = ['АКБ: 100%', 'Износ аккумулятора — 32%', 'Заряд батареи 100%'][int(key[0])]
        return dict(description='7435H RTX 3050 '+text, credits_used=5)
    monkeypatch.setattr(market.apish, 'listing', card)
    result = market.automatic_estimate(DEVICE,32,'ok','moderate')
    assert result['sample_size'] == 1
    assert result['accepted'][0]['battery_health'] == 68
    assert result['range']['recommended'] == 42500
    monkeypatch.setattr(market.apish, 'listing', lambda key: None)
    cached = market.automatic_estimate(DEVICE,32,'ok','moderate')
    assert cached['range'] == result['range']
    assert cached['credits_used'] == 0
    monkeypatch.setattr(market,'CACHE',market.CACHE/'empty')
    assert market.automatic_estimate(DEVICE,32)['range'] is None


def test_cache_fallback_is_bounded_and_exact(monkeypatch):
    from laptop_eval import automatic_market as market
    from datetime import timedelta
    def offline(*args):
        raise market.apish.SearchError('offline')
    monkeypatch.setattr(market.apish, 'search', offline)
    data = snapshot()
    path = market.cache_path(query_for(DEVICE), 'rossiya')
    for hours in [2, 25]:
        data['received_at'] = (datetime.now(timezone.utc)-timedelta(hours=hours)).isoformat()
        market.remember(path, data)
        if hours == 2:
            result = market.automatic_estimate(DEVICE,nationwide=True)
            assert 'offline' in result['warnings'][0]
            assert result['credits_used']==0
            with pytest.raises(market.apish.SearchError):
                market.automatic_estimate(DEVICE,nationwide=False)
        else:
            with pytest.raises(market.apish.SearchError):
                market.automatic_estimate(DEVICE,nationwide=True)


def test_cover_rejects_external_hosts():
    from laptop_eval.automatic_market import cover_review
    assert cover_review('https://img.avito.st.evil.test/image/a')=='нет доступного фото'


def test_seller_smart_and_photo_weight():
    from laptop_eval.automatic_market import price_band
    data = snapshot()
    data['listings'][2]['description'] += ' SMART: failed'
    data['listings'][1]['description'] += ' SMART: OK'
    result = analyze(DEVICE, data, 30, 'ok', 'good')
    assert result['sample_size'] == 2
    assert result['accepted'][1]['seller_smart'] == 'ok'
    before = result['range']['recommended']
    result['accepted'][1]['seller_views'] = {'lid': 5, 'screen': 5}
    price_band(result, DEVICE, 30, 'ok', 'good', {'lid':5, 'screen':5})
    assert result['range']['recommended'] > before
    price_band(result, DEVICE, 30, 'ok', 'good', {'lid':2, 'screen':2})
    assert result['range']['recommended'] < before


def test_second_page_deduplicates_ids_and_expands_shortlist(monkeypatch):
    from laptop_eval import automatic_market as market
    data = snapshot()
    data['listings'] += [dict(data['listings'][0], title='Other laptop', url=f'https://www.avito.ru/test/x_{i+100000}') for i in range(40)]
    page2 = snapshot()
    page2['listings'] = [dict(page2['listings'][0],url=f'https://www.avito.ru/test/x_{i+200000}',description=f'RTX 3050 model {i}') for i in range(15)]
    page2['listings'].insert(0,dict(page2['listings'][0],url='https://www.avito.ru/test/alias_200000'))
    def search(query,city,page=1):
        return deepcopy(data if page==1 else page2)
    monkeypatch.setattr(market.apish,'search',search)
    monkeypatch.setattr(market.apish,'listing',lambda key:dict(description=f'7435H RTX 3050 комплект {key}',credits_used=5))
    result=market.automatic_estimate(DEVICE,nationwide=True)
    assert result['search_stats']==dict(unique=58,candidates=18,opened=10,pages=2)
    assert len(result['accepted'])==7
    assert market.cpu_id('Ryzen 7 7435Н')=='7435h'
    assert market.gpu_id('RТХ3050')=='rtx 3050'


@pytest.mark.parametrize('price',[5000,150000])
def test_extreme_price_not_in_range(price):
    data = snapshot()
    data['listings'].append(dict(data['listings'][0],price=price,url='https://www.avito.ru/test/extra'))
    result = analyze(DEVICE,data,nationwide=True)
    assert result['sample_size']==3
    assert result['range']==dict(low=42400,recommended=53000,high=63600)
    assert [a['price'] for a in result['alternatives']] == [price]


def test_more_search_keeps_original_cards_and_fetches_five(monkeypatch):
    from laptop_eval import automatic_market as market
    data = snapshot()
    base = data['listings'][0]
    data['listings'] = [dict(base, url=f'https://www.avito.ru/test/item_{100000+i}', description=f'7435H RTX 3050 {i}') for i in range(18)]
    calls = []
    queries = []
    def search(query,city,**kwargs):
        queries.append(query)
        return deepcopy(data)
    def listing(code):
        calls.append(code)
        return dict(description=f'7435H RTX 3050 {code}',credits_used=5)
    monkeypatch.setattr(market.apish,'search',search)
    monkeypatch.setattr(market.apish,'listing',listing)
    first=market.automatic_estimate(DEVICE,market_model='Brand X17A')
    second=market.automatic_estimate(DEVICE,market_model='Brand X17A',expand=True)
    third=market.automatic_estimate(DEVICE,market_model='Brand X17A')
    assert queries == ['Brand X17A 7435h rtx 3050','Brand X17A']
    assert len(calls)==len(set(calls))==15
    assert first['sample_size']==10
    assert second['sample_size']==third['sample_size']==15
    assert third['credits_used']==0
