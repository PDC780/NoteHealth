"""Conservative text matching of API offers; never mark them owner-verified."""
import re
from datetime import datetime, timezone
from statistics import median
from urllib.parse import urlsplit
from .pricing import condition_factors
from . import apish


def normalized(text):
    return re.sub(r'[^a-zа-я0-9]+', ' ', str(text).lower().replace('ё', 'е')).strip()


def cpu_id(text):
    match = re.search(r'\b(\d{4,5}(?!gb\b|tb\b|mhz\b|ti\b)[a-z]{1,3})\b', normalized(text))
    return match.group(1) if match else None


def gpu_id(text):
    match = re.search(r'\b(rtx|gtx|rx)\s*(\d{3,4})\s*(ti|super|xt)?\b', normalized(text))
    return ' '.join(x for x in match.groups() if x) if match else None


def capacities(text):
    text = text.lower()
    pair = re.search(r'\b(8|12|16|24|32|48|64|96|128)\s*/\s*(128|256|512|1000|1024|2000|2048)\b', text)
    ram = re.search(r'(?:оператив\w*\s*(?:память)?|ram|озу|ddr[345])\s*[:\-]?\s*(8|12|16|24|32|48|64|96|128)\s*(?:гб|gb)', text)
    ram = ram or re.search(r'\b(8|12|16|24|32|48|64|96|128)\s*(?:гб|gb)\s*(?:ram|ddr|озу|оператив)', text)
    disk = re.search(r'\b(ssd|hdd)\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*(тб|tb|гб|gb)', text)
    reverse = re.search(r'\b(\d+(?:[.,]\d+)?)\s*(тб|tb|гб|gb)\s*(ssd|hdd)\b', text)
    size, kind = None, None
    if disk or reverse:
        kind, value, unit = disk.groups() if disk else (reverse[3], reverse[1], reverse[2])
        size = float(value.replace(',', '.')) * (1024 if unit in ('тб', 'tb') else 1)
        kind = kind.upper()
    elif pair:
        size = float(pair[2])
        kind = 'SSD' if re.search(r'\bssd\b', text) else None
    return float(ram[1]) if ram else float(pair[1]) if pair else None, size, kind


def city_slug(value):
    value = normalized(value)
    return {'питер': 'sankt-peterburg', 'спб': 'sankt-peterburg', 'санкт петербург': 'sankt-peterburg',
            'sankt peterburg': 'sankt-peterburg', 'москва': 'moskva', 'moskva': 'moskva'}.get(value, value.replace(' ', '-'))


def model_tokens(value):
    words = normalized(value).split()
    codes = [w for w in words if re.search(r'[a-zа-я]', w) and re.search(r'\d', w)]
    return codes or [w for w in words if w not in ('series', 'серия', 'ноутбук', 'laptop', 'x', 'treme')]


def query_for(device, market_model=''):
    cpu, gpu = cpu_id(device.cpu), gpu_id(device.gpu)
    if not cpu or not gpu:
        raise ValueError('Не удалось однозначно определить CPU и видеокарту для автосравнения. Уточните их названия или используйте ручные аналоги.')
    return ' '.join([market_model.strip() or (' '.join(model_tokens(device.model)) if device.model.lower().endswith(' series') else device.model), cpu, gpu])[:200]



def battery_health(text):
    text = text.lower().replace('ё','е')
    number = r'(\d{1,3}(?:[.,]\d+)?)\s*%'
    battery = r'(?:акб|батаре[яи]|аккумулятор[а]?|battery)'
    sep = r'[\s:.,—–=\-]*(?:(?:около|составляет|на)\s+)?'
    health = r'(?:(?:остаточная|максимальная|текущая)\s+емкость|здоровье|емкость|состояние|health|soh|ресурс)'
    for wear, pattern in [
        (True, r'износ(?:а)?'+sep+battery+sep),
        (True, battery+sep+r'износ'+sep),
        (False, health+sep+battery+sep),
        (False, battery+sep+health+sep),
        (False, r'\bsoh'+sep)]:
        match = re.search(pattern+number, text)
        if match:
            value = float(match[1].replace(',', '.'))
            if 0 <= value <= 100:
                return 100-value if wear else value
    return None


def analyze(device, snapshot, battery_wear=None, smart_risk='unknown', cosmetic='unknown',
            market_model='', nationwide=False):
    factors = condition_factors(battery_wear, smart_risk, cosmetic)
    tokens = model_tokens(market_model or device.model)
    cpu, gpu = cpu_id(device.cpu), gpu_id(device.gpu)
    accepted, rejected, seen_urls, seen_content = [], [], set(), set()
    target_ram = next((x for x in (4,8,12,16,24,32,48,64,96,128) if .95*x <= device.ram_gb <= x), device.ram_gb)
    for index, row in enumerate(snapshot['listings']):
        text = ' '.join(str(row.get(k) or '') for k in ('title','description','params'))
        words = normalized(text).split()
        reasons = []
        health = battery_health(text)
        if row.get('closed'):
            reasons.append('Объявление закрыто или удалено')
        if row.get('detail_failed'):
            reasons.append('Не удалось проверить описание карточки')
        if health is None and battery_wear is not None:
            ambiguous = re.search(r'(?<!заряд )(?<!заряда )\b(?:акб|батаре[яи]|аккумулятора?|battery)[\s:—–=\-]*(\d{1,3}(?:[.,]\d+)?)\s*%', text, re.I)
            new = re.search(r'(?:новая|новый)\s+(?:акб|батарея|аккумулятор)|(?:акб|батарея|аккумулятор)\s+(?:новая|новый)', text, re.I)
            if (ambiguous and abs(float(ambiguous[1].replace(',','.'))-(100-battery_wear)) > 10) or (new and battery_wear > 10):
                reasons.append('Продавец указал новую батарею или несопоставимый процент без уточнения ёмкости')

        if health is not None and battery_wear is not None and abs(health-(100-battery_wear)) > 10:
            reasons.append(f'Батарея продавца {health:g}%, ваша {100-battery_wear:.2f}%. Разница больше 10 п. п.')
        if re.search(r'вздут|не держит заряд|без акб|ошибки smart|неисправен ssd|разбит|трещин[аы]|скол[ыа]? на корпусе',text,re.I):
            reasons.append('Есть признаки серьёзных повреждений или неисправности')
        surface = re.sub(r'(?:нет|без)\s+(?:царапин|пот[её]ртостей)(?:\s+и\s+пот[её]ртостей)?', '', text, flags=re.I)
        if re.search(r'царапин[аы]|потертости|потёртости',surface,re.I) and not re.search(r'(?:царапины|пот[её]ртости) отсутствуют',surface,re.I):
            reasons.append('Видимые повреждения аналога — исключён из базовой цены')
        if not tokens or not all(token in words for token in tokens): reasons.append('Модель/серия не подтверждена текстом')
        if not cpu or cpu_id(text) != cpu: reasons.append('Процессор не совпадает или не указан')
        if not gpu or gpu_id(text) != gpu: reasons.append('Видеокарта не совпадает или не указана')
        if re.search(r'на запчаст|под восстанов|неисправ|не включ|не работа|разбор|первоначальн|первый взнос|в месяц|рассрочк', text, re.I):
            reasons.append('В описании есть неисправность, запчасти или неоднозначная цена')
        if re.search(r'\bновый\b', normalized(text)) and 'как новый' not in normalized(text):
            reasons.append('Возможно новое устройство; база сравнения — б/у')
        price = row.get('price')
        if not isinstance(price, (int,float)) or not 100 <= price <= 10_000_000: reasons.append('Нет достоверного числового значения цены в рублях')
        path_city = urlsplit(row['url']).path.strip('/').split('/')[0]
        if not nationwide and city_slug(row.get('city') or path_city) != city_slug(device.city):
            reasons.append('Город отличается или не установлен')
        ram, storage, kind = capacities(text)
        if ram is not None and not .5 <= ram/target_ram <= 2: reasons.append('Сильно отличается память')
        if storage is not None and not .5 <= storage/device.storage_gb <= 2: reasons.append('Сильно отличается объём накопителя')
        if kind is not None and kind != device.storage_type: reasons.append('Другой тип накопителя')
        identity = urlsplit(row['url']).path.rstrip('/')
        fingerprint = (normalized(row.get('description')), price)
        if identity in seen_urls or (fingerprint[0] and fingerprint in seen_content): reasons.append('Повтор ссылки или одинакового описания и цены')
        if reasons:
            rejected.append({'input_index':index,'url':row['url'],'title':row['title'],'reasons':reasons})
            continue
        seen_urls.add(identity); seen_content.add(fingerprint)
        adjustment = 1 + (.04*(target_ram/ram-1) if ram else 0) + (.06*(device.storage_gb/storage-1) if storage else 0)
        adjustment = max(.85, min(1.15, adjustment))
        if health is not None and battery_wear is not None:
            adjustment /= 1 - .15*(100-health)/100
        accepted.append({'full_description':bool(row.get('full_description')),'battery_health':health,'model':row['title'], 'cpu':cpu, 'gpu':gpu, 'ram_gb':ram, 'storage_gb':storage,
                         'storage_type':kind, 'city':row.get('city') or path_city, 'price':price, 'url':row['url'],
                         'observed_at':snapshot['received_at'][:10], 'source':'apish_text_match', 'verified':False,
                         'condition':'not_inspected', 'configuration_factor':round(adjustment,4),
                         'adjusted_price':round(price*adjustment,2), 'input_index':index,
                         'description':row.get('description',''),
                         'missing_specs':[k for k,v in [('ram_gb',ram),('storage_gb',storage),('storage_type',kind)] if v is None]})
    warnings = ['Предварительная оценка по ценам объявлений через API.SH, не по завершённым сделкам.',
                'Совпадение модели, CPU и GPU проверено по тексту. Исправность и внешнее состояние продавцов не проверены; базовая цена предполагает рабочее состояние.',
                'Коэффициенты учебные; отсутствующие характеристики аналогов не подставляются из вашего ноутбука.']
    known = [a for a in accepted if a['battery_health'] is not None]
    if battery_wear is not None and known:
        for a in accepted:
            if a['battery_health'] is None:
                rejected.append({'url':a['url'],'input_index':a['input_index'],'reasons':['Приоритет отдан аналогам с указанной ёмкостью']})
        accepted = known
    if any(a['battery_health'] is None for a in accepted):
        warnings.append('Для части объявлений ёмкость неизвестна. По ним применена только поправка за износ вашего аккумулятора. Совпадение батарей не подтверждено.')
    if cosmetic == 'unknown': warnings.append('Оценка без внешнего состояния: косметическая поправка не применена, диапазон расширен.')
    if battery_wear is None: warnings.append('Износ батареи неизвестен.')
    if smart_risk == 'unknown': warnings.append('Состояние дисков не подтверждено.')
    if nationwide: warnings.append('Сравнение по всей России: местные цены могут отличаться.')
    if snapshot.get('provider_cached'): warnings.append('Поставщик использовал кэш; предложения могли измениться.')
    result = {'status':'insufficient_data','range':None,'accepted':accepted,'rejected':rejected,
              'factors':factors,'warnings':warnings,'currency':'RUB','market_origin':'apish_automatic',
              'market_received_at':snapshot['received_at'],'provider_fetched_at':snapshot.get('provider_fetched_at'),
              'search_scope':'russia' if nationwide else device.city,'credits_used':snapshot.get('credits_used'),
              'provenance':'Автоматический отбор по тексту объявлений; пользователем аналоги не проверены.'}
    if not accepted:
        warnings.append('Нет сопоставимых предложений. Укажите модель с наклейки (например, MAIBENBEN X17A), выберите поиск по России или добавьте аналоги вручную.')
        return result
    if len(accepted) < 3:
        warnings.append(f'Только {len(accepted)} подходящих объявлений. Это ориентир с высокой неопределённостью.')
    values = [row['adjusted_price'] for row in accepted]
    center = median(values); mad = median(abs(v-center) for v in values)
    uncertainty = max(.40 if len(values) < 3 else .25, min(.6, 1.4826*mad/center))
    if cosmetic == 'unknown' or any(a['battery_health'] is None or a['missing_specs'] for a in accepted): uncertainty = min(.65, uncertainty+.1)
    adjusted = center*factors['total']
    result.update(status='estimate',baseline=round(center),sample_size=len(values),confidence='низкая',uncertainty=uncertainty,
                  range={'low':round(adjusted*(1-uncertainty)), 'recommended':round(adjusted),'high':round(adjusted*(1+uncertainty))})
    return result


def automatic_estimate(device, battery_wear=None, smart_risk='unknown', cosmetic='unknown', market_model='', nationwide=False):
    query = query_for(device, market_model)
    snapshot = apish.search(query, 'rossiya' if nationwide else city_slug(device.city))
    preliminary = analyze(device,snapshot,battery_wear,smart_risk,cosmetic,market_model,nationwide)
    candidates = [a['input_index'] for a in preliminary['accepted']]
    # A short preview can omit the CPU or GPU. Try the same model first.
    candidates += [a['input_index'] for a in preliminary['rejected']
                   if all(reason.startswith(('Процессор','Видеокарта')) for reason in a['reasons'])]
    checked = []
    credits = snapshot.get('credits_used')
    for index in candidates[:3]:
        row = snapshot['listings'][index]
        match = re.search(r'_(\d{6,})/?$', urlsplit(row['url']).path)
        if not match:
            row['detail_failed'] = True
            checked.append(row)
            continue
        detail = apish.listing(match[1])
        checked.append(row)
        if not detail:
            credits = None
            row['detail_failed'] = True
            continue
        cost = detail.get('credits_used')
        credits = credits + cost if isinstance(credits,(int,float)) and isinstance(cost,(int,float)) else None
        if detail.get('closed'):
            row['closed'] = True
        elif detail.get('description'):
            row.update(description=detail['description'], full_description=True,
                       params=row.get('params','')+' '+detail.get('params',''))
            if detail.get('currency') == 'RUB':
                row['price'] = detail.get('price')
        else:
            row['detail_failed'] = True
        if detail.get('cached'):
            snapshot['provider_cached'] = True
    if checked:
        snapshot['listings'] = checked
    snapshot['credits_used'] = credits
    result = analyze(device,snapshot,battery_wear,smart_risk,cosmetic,market_model,nationwide)
    if checked:
        count = sum(bool(a.get('full_description')) for a in checked)
        result['warnings'].insert(0,f'Получено полных описаний: {count} из {len(checked)}. Фото продавцов не проверялись.')
    if battery_wear is not None:
        result['warnings'].insert(0,f'Ваша батарея: остаточная ёмкость {100-battery_wear:.2f}%. Допуск сравнения ±10 п. п.')
    result['warnings'].append(f"Поправки к базе: батарея ×{result['factors']['battery']}, диск ×{result['factors']['storage']}, внешний вид ×{result['factors']['cosmetic']}.")
    if checked:
        for rejected in result['rejected']:
            rejected['input_index'] = candidates[rejected['input_index']]
        for accepted in result['accepted']:
            accepted['input_index'] = candidates[accepted['input_index']]
        result['rejected'].extend(a for a in preliminary['rejected'] if a['input_index'] not in candidates[:3])
    result['search_query'] = query
    return result
