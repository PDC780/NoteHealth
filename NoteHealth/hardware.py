"""Local, bounded hardware checks. Measurements are never replaced with guesses."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import statistics
import tempfile
import time
from pathlib import Path

try:
    import psutil
except ImportError:  # Report missing dependency rather than fabricating a result.
    psutil = None

MIB = 1024 * 1024


def check(name, value=None, unit=None, status="measured", detail=None):
    return {"name": name, "value": value, "unit": unit, "status": status, "detail": detail}


def unavailable(name, reason):
    return check(name, status="unavailable", detail=reason)


def failed(name, reason):
    return check(name, status="error_detected", detail=reason)


def cpu_benchmark(seconds=3.0):
    """Fixed SHA-256 workload, reporting throughput rather than a vendor score."""
    block = b"NoteHealth hardware benchmark v1" * 1024
    samples = []
    for _ in range(3):
        start = time.perf_counter()
        count = 0
        while time.perf_counter() - start < seconds / 3:
            hashlib.sha256(block).digest()
            count += 1
        samples.append(count * len(block) / (time.perf_counter() - start) / MIB)
    return round(statistics.median(samples), 1)


def memory_benchmark():
    size = 64 * MIB
    source = bytearray(os.urandom(size))
    times = []
    for _ in range(3):
        start = time.perf_counter()
        target = source[:]
        if target != source:
            raise RuntimeError("Ошибка проверки памяти")
        times.append(time.perf_counter() - start)
    return round(size / MIB / statistics.median(times), 1)


def verify_disk_data(stream, payload, blocks):
    """Verify only our temporary file, including truncation and extra bytes."""
    for index in range(blocks):
        if stream.read(len(payload)) != payload:
            raise RuntimeError(f"Прочитанные данные отличаются от записанных: блок {index + 1}")
    if stream.read(1):
        raise RuntimeError("Размер прочитанного файла больше ожидаемого")


def disk_benchmark():
    """A bounded 64 MiB sequential write/read in the system temp directory."""
    payload = os.urandom(MIB)
    with tempfile.TemporaryDirectory(prefix="notehealth-") as directory:
        path = Path(directory) / "test.bin"
        start = time.perf_counter()
        with path.open("wb") as stream:
            for _ in range(64):
                stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        write = 64 / max(time.perf_counter() - start, 1e-9)
        start = time.perf_counter()
        with path.open("rb") as stream:
            verify_disk_data(stream, payload, 64)
        read = 64 / max(time.perf_counter() - start, 1e-9)
    return round(write, 1), round(read, 1)


def snapshot():
    result = {"platform": platform.platform(), "machine": platform.machine(), "checks": {}, "conditions": {}, "warnings": []}
    c = result["checks"]
    c["cpu_model"] = check("Модель процессора", platform.processor() or None) if platform.processor() else unavailable("Модель процессора", "ОС не сообщила модель")
    c["cpu_benchmark"] = check("CPU SHA-256", cpu_benchmark(), "МиБ/с", detail="3 секунды, медиана трёх интервалов; сравнивайте только ту же версию теста")
    try:
        c["memory_benchmark"] = check("Копирование памяти", memory_benchmark(), "МиБ/с", detail="64 МиБ с проверкой копии; проверен только выделенный буфер, не вся RAM")
    except RuntimeError as exc:
        c["memory_benchmark"] = failed("Проверка копии памяти", str(exc))
    except (MemoryError, OSError) as exc:
        c["memory_benchmark"] = unavailable("Копирование памяти", str(exc))
    try:
        write, read = disk_benchmark()
        c["disk_write"] = check("Запись в системный временный каталог", write, "МиБ/с", detail="64 МиБ; файловый кэш влияет на результат")
        c["disk_read"] = check("Чтение и сверка временного файла", read, "МиБ/с", detail="64 МиБ побайтно сверены; кэш влияет на результат. Вся поверхность диска не проверена")
        c["disk_integrity"] = check("Целостность временного файла", True, detail="Совпали все 64 МиБ; не проверяет все секторы и не исключает скрытые сбои")
    except RuntimeError as exc:
        c["disk_integrity"] = failed("Целостность временного файла", str(exc))
        c["disk_write"] = unavailable("Скорость записи", "Проверка целостности не пройдена")
        c["disk_read"] = unavailable("Скорость чтения", "Проверка целостности не пройдена")
    except (OSError, PermissionError) as exc:
        c["disk_integrity"] = unavailable("Целостность временного файла", str(exc))
        c["disk_write"] = unavailable("Скорость записи", str(exc))
        c["disk_read"] = unavailable("Скорость чтения", str(exc))
    if psutil is None:
        for key, name in [("ram", "ОЗУ"), ("battery", "Батарея"), ("temperatures", "Температуры")]:
            c[key] = unavailable(name, "Установите psutil")
        result["warnings"].append("psutil не установлен: сведения о памяти, батарее и датчиках недоступны")
    else:
        c["ram"] = check("Объём ОЗУ", round(psutil.virtual_memory().total / (1024 ** 3), 1), "ГиБ")
        battery = psutil.sensors_battery()
        if battery is None:
            c["battery"] = unavailable("Заряд батареи", "Датчик батареи недоступен")
        else:
            c["battery"] = check("Заряд батареи", round(battery.percent, 1), "%", detail="Текущий заряд не показывает износ")
            result["conditions"]["power"] = "сеть" if battery.power_plugged else "батарея"
        try:
            sensors = psutil.sensors_temperatures()
            values = [entry.current for entries in sensors.values() for entry in entries if entry.current is not None]
            c["temperatures"] = check("Максимум датчиков температуры", max(values), "°C") if values else unavailable("Температуры", "ОС не открыла датчики через psutil")
        except (AttributeError, OSError):
            c["temperatures"] = unavailable("Температуры", "Датчики не поддерживаются")
        result["conditions"]["cpu_percent_after_test"] = psutil.cpu_percent(interval=0.1)
    for key, name in [("gpu", "Производительность GPU"), ("smart", "SMART накопителя"), ("battery_wear", "Износ батареи"), ("display", "Дефекты экрана"), ("ports", "Работа портов и устройств ввода")]:
        c[key] = unavailable(name, "Требует отдельного системного API, разрешений или интерактивной проверки")
    result["warnings"].append("Короткий тест CPU однопоточный; он не проверяет все ядра, троттлинг и стабильность")
    return result


def grade(report):
    """Score only supported health evidence; no absolute performance claim without a reference set."""
    checks = report["checks"]
    health = []
    notes = []
    detected = [c['name'] for c in checks.values() if c['status'] == 'error_detected']
    if detected:
        notes.append('Обнаружено несовпадение данных: ' + ', '.join(detected) + '. Требуется повторная диагностика; конкретный неисправный компонент ещё не установлен.')
    temp = checks.get("temperatures", {})
    if temp.get("status") == "measured":
        value = temp["value"]
        points = 100 if value < 85 else 75 if value < 95 else 40
        health.append(("Температура в момент проверки", points))
        if points < 100:
            notes.append(f"Зафиксирована температура {value} °C; проверьте охлаждение и нагрузку")
    for key in ("disk_write", "disk_read"):
        item = checks.get(key, {})
        if item.get("status") == "measured" and item["value"] <= 0:
            health.append((item["name"], 0))
    # A temperature snapshot cannot establish overall hardware health.
    score = None
    measured = sum(c["status"] == "measured" for c in checks.values())
    report["scores"] = {
        "health": score,
        "performance": None,
        "overall": None,
        "explanation": "Оценка состояния основана только на доступных показателях. Производительность требует базы сравнения для этой версии тестов.",
        "health_components": health,
        "coverage": {"measured": measured, "total": len(checks)},
    }
    report["warnings"].extend(notes)
    return report


def run():
    return grade(snapshot())


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
