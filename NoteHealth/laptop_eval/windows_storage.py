"""Read Windows storage health without tests, writes or repair commands."""
import json
import math
import subprocess

SCRIPT = r"""[Console]::OutputEncoding=[Text.UTF8Encoding]::new();
$ErrorActionPreference='Stop';
$rows=@(Get-PhysicalDisk | ForEach-Object {
    $disk=$_; $counter=$null; $unavailable=$false;
    try { $counter=$disk | Get-StorageReliabilityCounter -ErrorAction Stop }
    catch { $unavailable=$true }
    @{external=([string]$disk.BusType -eq "USB");model=$disk.FriendlyName;size_bytes=$disk.Size;media_type=[string]$disk.MediaType;
      health=[string]$disk.HealthStatus;operational=@($disk.OperationalStatus | ForEach-Object { [string]$_ });
      temperature=$counter.Temperature;wear=$counter.Wear;hours=$counter.PowerOnHours;
      read_errors=$counter.ReadErrorsUncorrected;write_errors=$counter.WriteErrorsUncorrected;
      counters_unavailable=$unavailable}
}); ConvertTo-Json -InputObject $rows -Depth 4 -Compress
"""


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def interpret(row):
    health = row.get('health')
    risk = {'Healthy': 'ok', 'Warning': 'warning', 'Unhealthy': 'critical'}.get(health, 'unknown')
    values = {key: number(row.get(key)) for key in ('temperature', 'wear', 'hours', 'read_errors', 'write_errors')}
    if risk != 'critical' and (any((values[k] or 0) > 0 for k in ('read_errors', 'write_errors')) or (values['wear'] or 0) >= 100):
        risk = 'warning'
    return {'external': row.get('external') is True, 'model': str(row.get('model') or 'Модель неизвестна'), 'size_bytes': number(row.get('size_bytes')),
            'media_type': row.get('media_type'), 'health': health, 'risk': risk,
            **values, 'counters_unavailable': row.get('counters_unavailable', True),
            'source': 'Windows Storage API',
            'note': 'Статус Windows — ограниченная проверка. Сам по себе он не заменяет подробные показатели SMART или проверку поверхности.'}


def collect_windows_storage(run):
    try:
        code, text = run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', SCRIPT], timeout=30)
        if code:
            raise ValueError('Windows storage unavailable')
        rows = json.loads(text)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError('Invalid storage response')
        return [interpret(row) for row in rows], [] if rows else ['Windows не вернула список физических дисков.']
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return [], ['Состояние физических дисков через Windows недоступно. Возможны ограничения прав или драйвера.']
