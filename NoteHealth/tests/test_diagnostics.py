"""Synthetic telemetry, never claims about the developer's hardware."""
import io
import json
import subprocess
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from integration import router
from laptop_eval import diagnostics
from laptop_eval.health import summarize_smart, assess_inventory
import hardware

api = FastAPI()
api.include_router(router)
client = TestClient(api)


@pytest.mark.parametrize('code,risk', [(0,'ok'), (1,'unknown'), (2,'unknown'), (4,'unknown'),
                                      (8,'critical'), (16,'critical'), (32,'warning'),
                                      (64,'warning'), (128,'warning'), (12,'critical')])
def test_exit_bits_not_lost_when_passed_is_true(code, risk):
    result = summarize_smart({'smart_status': {'passed': True}}, exit_status=code)
    assert result['risk'] == risk
    assert result['read_complete'] is (not bool(code & 7))


@pytest.mark.parametrize('nvme,code', [
    ({'media_errors': 3}, 'nvme_media_errors'),
    ({'percentage_used': 105}, 'nvme_endurance'),
    ({'available_spare': 9, 'available_spare_threshold': 10}, 'nvme_spare')])
def test_nvme_evidence_retained(nvme, code):
    result = summarize_smart({'smart_status': {'passed': True}, 'nvme_smart_health_information_log': nvme})
    assert result['risk'] == 'warning'
    assert result['findings'][0]['code'] == code


def test_crc_count_not_surface_wear():
    result = summarize_smart({'smart_status': {'passed': True}, 'ata_smart_attributes': {
        'table': [{'id':199,'raw': {'value': 12}}]}})
    assert result['risk'] == 'ok'
    assert result['findings'][0]['severity'] == 'info'


@pytest.mark.parametrize('payload', [
    {'smart_status': {'passed': 'true'}}, {'ata_smart_attributes': {'table': None}},
    {'nvme_smart_health_information_log': {'critical_warning': 'bad'}},
    {'nvme_smart_health_information_log': {'percentage_used': -1}},
    {'smartctl': {'exit_status': True}}, {'temperature': []}])
def test_malformed_fields_do_not_pass(payload):
    result = summarize_smart({'smart_status': {'passed': True}, **payload})
    assert result['risk'] == 'unknown'
    assert result['warnings']
    json.dumps(result, allow_nan=False)


def test_one_failed_probe_does_not_skip_other_disks(monkeypatch):
    monkeypatch.setattr(diagnostics.shutil, 'which', lambda _: 'smartctl')
    calls = []
    def fake(args, timeout=20):
        calls.append(args)
        if '--scan' in args:
            return 0, json.dumps({'devices': [{'name':'/dev/a'}, {'name':'/dev/b'}, {'name':'/dev/c'}]})
        if args[-1] == '/dev/a':
            raise subprocess.TimeoutExpired(args, timeout)
        if args[-1] == '/dev/b':
            return 0, '{bad-json'
        return 8, json.dumps({'smart_status': {'passed': False}})
    monkeypatch.setattr(diagnostics, 'run', fake)
    records, errors = diagnostics.collect_smart()
    assert [r['risk'] for r in records] == ['unknown', 'unknown', 'critical']
    assert len(errors) == 2
    assert not any('-t' in args for args in calls)


def test_smart_unavailable_is_not_healthy(monkeypatch):
    monkeypatch.setattr(diagnostics.shutil, 'which', lambda _: None)
    records, errors = diagnostics.collect_smart()
    assert records == [] and errors
    assert assess_inventory([], records)['storage_risk'] == 'unknown'


def test_partial_battery_and_storage_not_silently_complete():
    report = assess_inventory([{'wear_percent': 15}, {'wear_percent': None}],
                              [{'risk':'ok'}], smart_complete=False)
    assert report['valuation_inputs'] == {'battery_wear': None, 'smart_risk':'unknown'}
    assert report['overall_score'] is None
    assert len(report['missing']) == 2


def test_positive_failure_evidence_survives_partial_coverage():
    report = assess_inventory([{'wear_percent':45}], [{'risk':'critical'}, {'risk':'unknown'}], False)
    assert report['storage_risk'] == 'critical'
    assert report['actions']
    assert report['valuation_inputs']['battery_wear'] == 45


def test_import_smart_preserves_provenance_and_omits_serial():
    data = {'serial_number':'PRIVATE', 'smart_status':{'passed':True}, 'smartctl':{'exit_status':64}}
    response = client.post('/hardware/import-smart', files={'file':('smart.json',json.dumps(data))})
    assert response.status_code == 200
    result = response.json()
    assert result['origin'] == 'imported_smartctl'
    assert result['collected_at'] is None
    assert result['smart'][0]['risk'] == 'warning'
    assert 'PRIVATE' not in response.text


@pytest.mark.parametrize('data', [b'{}', b'[]', b'null', b'{bad', b'{"smartctl":NaN}', b'x'*2_000_001], ids=['empty-object','array','null','syntax','nan','too-large'])
def test_invalid_smart_upload(data):
    assert client.post('/hardware/import-smart', files={'file':('bad.json',data)}).status_code == 400


def test_import_battery_capacity_not_charge():
    xml = '<BatteryReport><Batteries><Battery><DesignCapacity>50000</DesignCapacity><FullChargeCapacity>30000</FullChargeCapacity><CycleCount>100</CycleCount></Battery></Batteries></BatteryReport>'
    response = client.post('/hardware/import-battery', files={'file':('battery.xml',xml)})
    assert response.status_code == 200
    result = response.json()
    assert result['batteries'][0]['wear_percent'] == 40
    assert result['assessment']['storage_risk'] == 'unknown'


@pytest.mark.parametrize('xml', ['<invalid', '<root/>', '<!DOCTYPE x [<!ENTITY z "x">]><root/>'])
def test_invalid_battery_upload(xml):
    assert client.post('/hardware/import-battery', files={'file':('battery.xml',xml)}).status_code == 400


@pytest.mark.parametrize('data', [b'abcdabce', b'abcdabc', b'abcdabcdx'])
def test_disk_verification_detects_corruption_truncation_and_extra_data(data):
    with pytest.raises(RuntimeError):
        hardware.verify_disk_data(io.BytesIO(data), b'abcd', 2)


def test_disk_verification_matching_content():
    hardware.verify_disk_data(io.BytesIO(b'abcdabcd'), b'abcd', 2)


def test_integrity_errors_do_not_abort_other_checks(monkeypatch):
    monkeypatch.setattr(hardware, 'psutil', None)
    monkeypatch.setattr(hardware, 'cpu_benchmark', lambda: 100)
    def failure():
        raise RuntimeError('synthetic mismatch')
    monkeypatch.setattr(hardware, 'memory_benchmark', failure)
    monkeypatch.setattr(hardware, 'disk_benchmark', failure)
    report = hardware.run()
    assert report['checks']['memory_benchmark']['status'] == 'error_detected'
    assert report['checks']['disk_integrity']['status'] == 'error_detected'
    assert report['checks']['cpu_benchmark']['status'] == 'measured'
    assert report['scores']['overall'] is None
    assert any('несовпадение' in w for w in report['warnings'])
