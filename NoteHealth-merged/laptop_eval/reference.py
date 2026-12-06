import json
from .models import norm


def match_reference(device, path):
    entries = json.loads(path.read_text(encoding='utf-8'))
    matches = []
    for row in entries:
        if norm(device.model) not in [norm(x) for x in row['aliases']]:
            continue
        differences = []
        if not any(norm(x) in norm(device.cpu) for x in row['cpus']):
            differences.append('Процессор не найден в эталонном списке')
        if device.ram_gb > row['max_ram_gb']: differences.append('RAM выше указанного производителем максимума')
        if device.storage_type not in row['storage_types']: differences.append('Тип накопителя вне эталона')
        matches.append({'model': row['model'], 'source': row['source'], 'differences': differences,
                        'note': 'Сопоставление семейства; не подтверждает заводской SKU или подлинность.'})
    return matches or [{'note': 'Модель отсутствует в локальном датасете. Это не неисправность.'}]
