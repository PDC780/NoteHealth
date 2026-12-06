"""Bounded in-memory snapshots for the local, single-process application."""
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Lock
import time
import uuid


class EvidenceStore:
    def __init__(self, limit=32, ttl_seconds=7200, clock=time.monotonic):
        self.limit, self.ttl, self.clock = limit, ttl_seconds, clock
        self.entries = OrderedDict()
        self.lock = Lock()

    def _expire(self):
        now = self.clock()
        for key in list(self.entries):
            if self.entries[key][0] <= now:
                del self.entries[key]

    def put(self, snapshot):
        with self.lock:
            self._expire()
            key = uuid.uuid4().hex
            data = deepcopy(snapshot)
            data['diagnostic_id'] = key
            data['expires_at'] = (datetime.now(timezone.utc) + timedelta(seconds=self.ttl)).isoformat()
            self.entries[key] = (self.clock() + self.ttl, data)
            while len(self.entries) > self.limit:
                self.entries.popitem(last=False)
            return deepcopy(data)

    def get(self, key):
        with self.lock:
            self._expire()
            if key not in self.entries:
                raise KeyError(key)
            return deepcopy(self.entries[key][1])


def compare_evidence(snapshot, device, battery_wear, smart_risk):
    """Record actual conflicts; missing telemetry is not a contrary measurement."""
    differences = []
    inputs = snapshot.get('assessment', {}).get('valuation_inputs', {})
    for field, measured, declared in [
            ('battery_wear', inputs.get('battery_wear'), battery_wear),
            ('smart_risk', inputs.get('smart_risk', 'unknown'), smart_risk)]:
        if measured is None or measured == 'unknown':
            continue
        same = measured == declared
        if field == 'battery_wear' and declared is not None:
            same = abs(measured - declared) < 0.051  # UI displays tenths of a percent.
        if not same:
            differences.append({'field': field, 'measured': measured, 'declared': declared})
    for field in ('model', 'cpu'):
        measured, declared = snapshot.get(field), getattr(device, field)
        if measured and ' '.join(measured.casefold().split()) != ' '.join(declared.casefold().split()):
            differences.append({'field': field, 'measured': measured, 'declared': declared})
    return differences
