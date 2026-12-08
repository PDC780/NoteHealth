import json
from laptop_eval.windows_storage import collect_windows_storage, interpret


def test_missing_counters_are_not_zero_wear():
    result = interpret({'health': 'Healthy', 'counters_unavailable': True})
    assert result['risk'] == 'ok'
    assert result['wear'] is None
    assert result['read_errors'] is None
    assert result['counters_unavailable']


def test_errors_override_healthy_and_unknown_does_not_pass():
    assert interpret({'health': 'Healthy', 'read_errors': 2})['risk'] == 'warning'
    assert interpret({'health': 'Unhealthy', 'wear': 100})['risk'] == 'critical'
    assert interpret({'health': 'Unknown'})['risk'] == 'unknown'
    assert interpret({'wear': -1})['wear'] is None


def test_windows_read_failure_and_multiple_devices():
    assert collect_windows_storage(lambda *a, **k: (1, ''))[1]
    rows = [{'health': 'Healthy'}, {'health': 'Warning'}]
    records, errors = collect_windows_storage(lambda *a, **k: (0, json.dumps(rows)))
    assert [r['risk'] for r in records] == ['ok', 'warning']
    assert not errors
