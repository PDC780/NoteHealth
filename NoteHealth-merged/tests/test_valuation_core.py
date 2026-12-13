"""All offers below are synthetic fixtures, not collected Avito listings."""
from datetime import date
from dataclasses import asdict
from pathlib import Path
import csv
import io
import json
import pytest
from laptop_eval.models import Device, Comparable
from laptop_eval.market import import_csv, COLUMNS
from laptop_eval.pricing import estimate, condition_factors
from laptop_eval.diagnostics import battery_health, parse_battery_xml, summarize_smart
from laptop_eval.reference import match_reference
from laptop_eval.report import make_report, as_json, as_markdown

TODAY = date(2026, 10, 21)


@pytest.fixture
def device():
    return Device('Lenovo ThinkPad T480', 'Intel Core i5-8250U', 8, 256, 'SSD', 'Intel UHD 620', 'Казань')


def offer(device, i=0, **changes):
    values = dict(asdict(device), price=20000, url=f'https://example.org/synthetic/{i}',
                  observed_at=TODAY.isoformat(), source='authorized_import', verified=True)
    values.update(changes)
    return Comparable(**values)


@pytest.mark.parametrize('design,full,expected', [(50000,40000,20), (50000,51000,0), (0,100,None), (None,30,None), (10,20,None), (100,0,None), ('nan',1,None)])
def test_battery(design, full, expected):
    assert battery_health(design, full) == expected


def test_battery_xml_namespaces_and_multiple():
    text = '<BatteryReport xmlns="urn:test"><Batteries><Battery><DesignCapacity>100</DesignCapacity><FullChargeCapacity>70</FullChargeCapacity></Battery><Battery><DesignCapacity>200</DesignCapacity><FullChargeCapacity>180</FullChargeCapacity></Battery></Batteries></BatteryReport>'
    assert [x['wear_percent'] for x in parse_battery_xml(text)] == [30, 10]


@pytest.mark.parametrize('data,risk', [({},'unknown'), ({'smart_status':{'passed':True}},'ok'), ({'smart_status':{'passed':False}},'critical'), ({'nvme_smart_health_information_log':{'critical_warning':1}},'critical'), ({'nvme_smart_health_information_log':{'percentage_used':101}},'warning'), ({'ata_smart_attributes':{'table':[{'id':197,'raw':{'value':1}}]}},'warning')])
def test_smart(data, risk):
    assert summarize_smart(data)['risk'] == risk


def test_no_data_no_price(device):
    assert estimate(device, [], today=TODAY)['range'] is None


def test_median_and_explicit_factors(device):
    rows = [offer(device, i, price=p) for i,p in enumerate([19000,20000,21000,20000,900000])]
    result = estimate(device, rows, 20, 'ok', 'minor', today=TODAY)
    assert result['baseline'] == 20000
    assert result['range']['recommended'] == 18430
    assert result['range']['low'] < 18430 < result['range']['high']


@pytest.mark.parametrize('changes', [{'source':'demo'}, {'verified':False}, {'observed_at':'2026-01-01'}, {'observed_at':'2026-10-22'}, {'city':'Москва'}, {'cpu':'Other'}, {'gpu':'Other'}, {'condition':'broken'}, {'ram_gb':64}, {'storage_type':'HDD'}])
def test_filtering(device, changes):
    result = estimate(device, [offer(device, **changes)], today=TODAY)
    assert result['range'] is None
    assert result['rejected'][0]['reasons']


def test_duplicate_tracking_query(device):
    rows = [offer(device), offer(device, url='https://example.org/synthetic/0/?utm_source=x')]
    result = estimate(device, rows, today=TODAY)
    assert len(result['accepted']) == 1
    assert len(result['rejected']) == 1


def test_unknown_widens_range(device):
    rows = [offer(device, i) for i in range(5)]
    assert estimate(device, rows, today=TODAY)['uncertainty'] > estimate(device, rows, 0, 'ok', 'good', today=TODAY)['uncertainty']


@pytest.mark.parametrize('price', ['nan', 'inf', -1, 0])
def test_reject_bad_prices(device, price):
    with pytest.raises(ValueError): offer(device, price=price)


def test_csv_roundtrip(device):
    buf = io.StringIO(); writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader(); writer.writerow(asdict(offer(device)))
    assert import_csv(buf.getvalue().encode('utf-8-sig'))[0].verified


@pytest.mark.parametrize('data', [b'', b'a,b\n1,2', b'\xff\xfe'])
def test_bad_csv(data):
    with pytest.raises((ValueError, UnicodeError)): import_csv(data)


def test_bad_avito_host(device):
    with pytest.raises(ValueError): offer(device, source='avito_manual', url='https://avito.ru.evil.example/a')


def test_reference_and_report(device):
    path = Path(__file__).parents[1] / 'data/reference_specs.json'
    reference = match_reference(device, path)
    assert reference[0]['differences'] == []
    report = make_report(device, estimate(device, [], today=TODAY), {}, reference, 'unknown', '')
    assert json.loads(as_json(report))['pricing']['range'] is None
    assert 'недостаточно аналогов' in report['advertisement']
    assert 'прямое получение' in report['market_provenance'].lower()
    assert '## Фото' in as_markdown(report)


def test_factors_reject_invalid():
    with pytest.raises(ValueError): condition_factors(101)
