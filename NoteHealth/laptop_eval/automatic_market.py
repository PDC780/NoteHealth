"""Conservative text matching of API offers; never mark them owner-verified."""
import re
import hashlib, json, time
from pathlib import Path
from copy import deepcopy
from datetime import datetime, timezone
from statistics import median
from urllib.parse import urlsplit
from .pricing import condition_factors
from . import apish


def normalized(text):
    text = str(text).lower().replace('ё','е')
    # Mixed Cyrillic/Latin product codes occur even within one seller's description.
    table = str.maketrans('ахертсокмнву','axeptcokmhby')
    text = re.sub(r'\b(?:[rр][tт][xх]|[gг][tт][xх]|[rр][xх]|[a-zа-я]{0,3}\d{2,5}[a-zа-я]{0,3})\b',
                  lambda match: match[0].translate(table), text)
    return re.sub(r'[^a-zа-я0-9]+', ' ', text).strip()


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
    alternatives = []
    for index, row in enumerate(snapshot['listings']):
        text = ' '.join(str(row.get(k) or '') for k in ('title','description','params'))
        words = normalized(text).split()
        reasons = []
        comparison = []
        health = battery_health(text)
        smart = 'unknown'
        if re.search(r'\bsmart\b\s*[:—-]?\s*(?:failed|bad|warning|critical|плох|ошиб|предупрежд|критич)',text,re.I):
            smart = 'warning'
            reasons.append('Продавец сообщил о проблемах SMART')
        elif re.search(r'\bsmart\b\s*[:—-]?\s*(?:ok\b|good\b|passed\b|без ошибок|в норме)',text,re.I):
            smart = 'ok'

        if row.get('closed'):
            reasons.append('Объявление закрыто или удалено')
        if row.get('detail_failed'):
            reasons.append('Не удалось проверить описание карточки')
        if health is None and battery_wear is not None:
            ambiguous = re.search(r'(?<!заряд )(?<!заряда )\b(?:акб|батаре[яи]|аккумулятора?|battery)[\s:—–=\-]*(\d{1,3}(?:[.,]\d+)?)\s*%', text, re.I)
            new = re.search(r'(?:новая|новый)\s+(?:акб|батарея|аккумулятор)|(?:акб|батарея|аккумулятор)\s+(?:новая|новый)', text, re.I)
            if (ambiguous and abs(float(ambiguous[1].replace(',','.'))-(100-battery_wear)) > 10) or (new and battery_wear > 10):
                comparison.append('Продавец указал новую батарею или несопоставимый процент без уточнения ёмкости')

        if health is not None and battery_wear is not None and abs(health-(100-battery_wear)) > 10:
            comparison.append(f'Батарея продавца {health:g}%, ваша {100-battery_wear:.2f}%. Разница больше 10 п. п.')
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
        # API.SH returns the seller's spec fields as name/value pairs.
        def spec(name):
            matches = re.findall(name+r'''['"]\s*,\s*['"]value['"]\s*:\s*['"]?([\w.]+)''', str(row.get('params','')),re.I)
            return matches[-1] if matches else ''
        memory, disk = spec('Оперативная память, ГБ'), spec('Объ[её]м накопителей, ГБ')
        medium = spec('Конфигурация накопителей').upper()
        if memory.isdigit() and 0 < int(memory) <= 1024:
            ram = int(memory)
        if disk.isdigit() and 0 < int(disk) <= 100000:
            storage = int(disk)
        if medium in ('SSD','HDD'):
            kind = medium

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
        if comparison and not snapshot.get('preview'):
            alternatives.append(dict(input_index=index, url=row['url'], model=row['title'], price=price,
                                     city=row.get('city') or path_city, battery_health=health,
                                     ram_gb=ram, storage_gb=storage, reason=comparison[0]))
            continue
        accepted.append({'seller_smart':smart,'full_description':bool(row.get('full_description')),'battery_health':health,'model':row['title'], 'cpu':cpu, 'gpu':gpu, 'ram_gb':ram, 'storage_gb':storage,
                         'storage_type':kind, 'city':row.get('city') or path_city, 'price':price, 'url':row['url'],
                         'observed_at':snapshot['received_at'][:10], 'source':'apish_text_match', 'verified':False,
                         'condition':'not_inspected', 'configuration_factor':round(adjustment,4),
                         'adjusted_price':round(price*adjustment,2), 'input_index':index,
                         'description':row.get('description',''),
                         'missing_specs':[k for k,v in [('ram_gb',ram),('storage_gb',storage),('storage_type',kind)] if v is None]})
    warnings = ['Предварительная оценка по ценам объявлений через API.SH, не по завершённым сделкам.',
                'Совпадение модели, CPU и GPU проверено по тексту. Исправность и внешнее состояние продавцов не проверены; базовая цена предполагает рабочее состояние.',
                'Коэффициенты учебные; отсутствующие характеристики аналогов не подставляются из вашего ноутбука.']
    if len(accepted) >= 4 and not snapshot.get('preview'):
        prices = [a['adjusted_price'] for a in accepted]
        mid = median(prices)
        tolerance = max(.35*mid, 2.5*1.4826*median(abs(x-mid) for x in prices))
        outliers = [a for a in accepted if abs(a['adjusted_price']-mid)>tolerance]
        if len(accepted)-len(outliers)>=3:
            for a in outliers:
                accepted.remove(a)
                alternatives.append(dict(a,reason='Цена существенно отличается от остальных предложений'))
                rejected.append(dict(input_index=a['input_index'],url=a['url'],title=a['model'],
                                     reasons=['Нетипичная цена относительно медианы аналогов']))
                warnings.append(f"Вне расчёта: {a['price']} ₽ — нетипичная цена. {a['url']}")
    known = [a for a in accepted if a['battery_health'] is not None]
    if battery_wear is not None and known and not snapshot.get('preview'):
        for a in accepted:
            if a['battery_health'] is None:
                alternatives.append(dict(a,reason='Ёмкость неизвестна, есть аналоги с указанной ёмкостью'))
                rejected.append({'url':a['url'],'input_index':a['input_index'],'reasons':['Приоритет отдан аналогам с указанной ёмкостью']})
        accepted = known
    if any(a['battery_health'] is None for a in accepted):
        warnings.append('Для части объявлений ёмкость неизвестна. По ним применена только поправка за износ вашего аккумулятора. Совпадение батарей не подтверждено.')
    if cosmetic == 'unknown': warnings.append('Оценка без внешнего состояния: косметическая поправка не применена.')
    if battery_wear is None: warnings.append('Износ батареи неизвестен.')
    if smart_risk == 'unknown': warnings.append('Состояние дисков не подтверждено.')
    if nationwide: warnings.append('Сравнение по всей России: местные цены могут отличаться.')
    if snapshot.get('provider_cached'): warnings.append('Поставщик использовал кэш; предложения могли измениться.')
    result = {'alternatives':sorted(alternatives,key=lambda a:a['price']),'status':'insufficient_data','range':None,'accepted':accepted,'rejected':rejected,
              'factors':factors,'warnings':warnings,'currency':'RUB','market_origin':'apish_automatic',
              'market_received_at':snapshot['received_at'],'provider_fetched_at':snapshot.get('provider_fetched_at'),
              'search_scope':'russia' if nationwide else device.city,'credits_used':snapshot.get('credits_used'),
              'provenance':'Автоматический отбор по тексту объявлений; пользователем аналоги не проверены.'}
    if not accepted and alternatives:
        warnings.append('Похожие ноутбуки показаны ниже. Для расчёта не хватает сопоставимых данных.')
        return result
    if not accepted:
        warnings.append('Нет сопоставимых предложений. Укажите модель с наклейки (например, MAIBENBEN X17A), выберите поиск по России или добавьте аналоги вручную.')
        return result
    if len(accepted) < 3:
        warnings.append(f'Только {len(accepted)} подходящих объявлений. Это ориентир с высокой неопределённостью.')
    price_band(result, device, battery_wear, smart_risk, cosmetic)
    return result


def price_band(result, device, wear, smart, cosmetic, own=None):
    """Report observed adjusted offers separately from confidence in the estimate."""
    own = own or {}
    offers = result['accepted']
    total = result['factors']['total']
    for item in offers:
        weight = 1.0
        for key, target in [('ram_gb',device.ram_gb), ('storage_gb',device.storage_gb)]:
            actual = item[key]
            weight *= min(actual,target)/max(actual,target) if actual else .6
        if wear is not None:
            weight *= .65 if item['battery_health'] is None else 1-abs(item['battery_health']-(100-wear))/40
        if smart != 'unknown' and item['seller_smart'] == 'unknown':
            weight *= .8
        photos = item.get('seller_views',{})
        common = own.keys() & photos.keys()
        if common:
            gap = sum(abs(own[k]-photos[k]) for k in common)/len(common)
            weight *= (1+.1*len(common))/(1+gap)
        item['similarity_weight'] = round(weight,5)
        item['comparable_rub'] = round(item['adjusted_price']*total)
    values = [a['adjusted_price'] for a in offers]
    center = median(values)
    mad = median(abs(v-center) for v in values)
    # Winsorise only the centre, preserving the actual spread of the sample.
    limit = max(3*mad, .1*center)
    weights = [a['similarity_weight'] for a in offers]
    baseline = sum(w*min(center+limit,max(center-limit,v)) for w,v in zip(weights,values))/sum(weights)
    low, high = min(values)*total, max(values)*total
    result.update(status='estimate',baseline=round(baseline),sample_size=len(values),confidence='низкая',
                  uncertainty=round((high-low)/(2*baseline*total),4),
                  range={'low':round(low),'recommended':round(baseline*total),'high':round(high)})
    return result


CACHE = Path(__file__).resolve().parents[1] / '.vision-runtime' / 'market-cache'


def cache_path(query, city):
    return CACHE / (hashlib.sha256(json.dumps([query.casefold(), city]).encode()).hexdigest()+'.json')


def remember(path, snapshot):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob('*.json'):
            if time.time()-old.stat().st_mtime > 86400:
                old.unlink()
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(snapshot, ensure_ascii=False),encoding='utf8')
        temp.replace(path)
    except OSError:
        pass


def recent(path):
    try:
        data = json.loads(path.read_text(encoding='utf8'))
        age = time.time()-datetime.fromisoformat(data['received_at']).timestamp()
        if 0 <= age < 86400 and data['listings']:
            return data, age
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return None, None


def cover_review(url):
    if not url or not re.fullmatch(r'https://[a-z0-9]+[.]img[.]avito[.]st/image/[a-zA-Z0-9._?=&%/-]+',url):
        return 'нет доступного фото'
    try:
        from photo_vision import decode_photo, ask_model, image_part
        from view_guard import matching_views, similarities
        from photo_vision import VIEW_MODEL
        with apish.requests.get(url, timeout=(4,8), stream=True, allow_redirects=False) as response:
            if response.status_code != 200 or not response.headers.get('Content-Type','').startswith('image/'):
                return 'фото недоступно'
            raw = bytearray()
            for chunk in response.iter_content(65536):
                raw.extend(chunk)
                if len(raw)>5000000:
                    return 'слишком большое фото'
        image = decode_photo(bytes(raw))
        if image is None or not matching_views(similarities(image,VIEW_MODEL)):
            return 'ноутбук не распознан уверенно'
        from photo_vision import surface_review
        scores = similarities(image, VIEW_MODEL)
        label = max(scores, key=scores.get)
        if label == 'open':
            label = 'keyboard'
        if label not in ('keyboard','lid','screen','bottom','ports'):
            return 'неясный ракурс'
        ratings = {}
        surface_review({0:(1,image)}, {0:[label]}, [], ratings)
        return ratings or 'недостаточно деталей'
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, TypeError):
        return 'не удалось проверить фото'


def seller_surfaces(card):
    photos = card.get('images') or [card.get('cover')]
    ratings = {}
    for url in dict.fromkeys(photos[:4]):
        result = cover_review(url)
        if isinstance(result,dict):
            for view,score in result.items():
                ratings[view] = min(ratings.get(view,5),score)
    return ratings


VIEW_NAMES = {'lid':'крышка','bottom':'днище','keyboard':'панель клавиатуры','ports':'порты','screen':'экран'}


def automatic_estimate(device, battery_wear=None, smart_risk='unknown', cosmetic='unknown', market_model='', nationwide=False, seller_photos=False, surface_scores=None, expand=False):
    query = query_for(device, market_model)
    city = 'rossiya' if nationwide else city_slug(device.city)
    path = cache_path(query,city)
    saved, age = recent(path)
    reason = None
    if saved and age < 900 and saved.get('expanded'):
        reason = 'Повторный расчёт без нового запроса.'
    else:
        try:
            snapshot = apish.search(query,city)
        except apish.SearchError as exc:
            if not saved:
                raise
            reason = str(exc)
    if reason:
        snapshot = saved
        snapshot['credits_used'] = 0
    extend_saved = bool(expand and reason and age < 900 and saved.get('expanded'))
    limit = 10
    def shortlist():
        preview = analyze(device,dict(snapshot,preview=True),battery_wear,smart_risk,cosmetic,market_model,nationwide)
        picks = [a['input_index'] for a in preview['accepted']]
        pending = []
        for item in preview['rejected']:
            if not all(msg.startswith(('Процессор','Видеокарта')) for msg in item['reasons']):
                continue
            index = item['input_index']
            row = snapshot['listings'][index]
            text = ' '.join(str(row.get(k,'') or '') for k in ('title','description','params'))
            cpu, gpu = cpu_id(text), gpu_id(text)
            if (gpu and gpu != gpu_id(device.gpu)) or (cpu and cpu != cpu_id(device.cpu)):
                continue
            pending.append((-(bool(cpu)+bool(gpu)),index))
        picks.extend(i for _,i in sorted(pending))
        return preview,picks

    def unique(rows):
        seen = set()
        for row in rows:
            path_part = urlsplit(row['url']).path.rstrip('/')
            code = path_part.split('_')[-1]
            key = code if code.isdigit() else path_part
            if key not in seen:
                seen.add(key)
                yield row

    snapshot['listings'] = list(unique(snapshot['listings']))
    preliminary, candidates = shortlist()
    extra_error = None
    extra_query = (market_model.strip() or ' '.join(model_tokens(device.model)))[:200]
    alternate = bool(extra_query and (extend_saved or (not reason and len(snapshot['listings']) < 40 and len(candidates)<5)))
    if alternate or (not reason and len(candidates) < limit and len(snapshot['listings']) >= 40):
        try:
            if alternate:
                page = min(3, snapshot.get('model_pages',0)+1)
                extra = apish.search(extra_query,city,page=page, followup=True)
                snapshot['model_pages'] = page
                snapshot['extra_query'] = extra_query
            else:
                extra = apish.search(query,city,page=2)
            snapshot['listings'] = list(unique(snapshot['listings'] + extra['listings']))
            snapshot['pages'] = snapshot.get('pages',1)+1
            costs = [s.get('credits_used') for s in (snapshot, extra)]
            snapshot['credits_used'] = sum(costs) if all(isinstance(c,(int,float)) for c in costs) else None
            preliminary,candidates = shortlist()
        except apish.SearchError as exc:
            extra_error = str(exc)
    original = deepcopy(snapshot)
    previous = snapshot.get('cards', {})
    def has_card(index):
        code = urlsplit(snapshot['listings'][index]['url']).path.rstrip('/').split('_')[-1]
        return code in previous
    reused_indices = [i for i in candidates if has_card(i)]
    pending = [i for i in candidates if not has_card(i)]
    offline = bool(reason and not extend_saved)
    if extend_saved or (offline and previous):
        selected = reused_indices + (pending[:5] if extend_saved else [])
    else:
        selected = candidates[:limit]
    if not selected and candidates:
        selected = candidates[:limit]
    if extend_saved:
        reason = 'Дополнительный поиск с сохранением ранее проверенных карточек.'
    checked = []
    credits = snapshot.get('credits_used')
    for index in selected:
        row = snapshot['listings'][index]
        match = re.search(r'_(\d{6,})/?$', urlsplit(row['url']).path)
        if not match:
            row['detail_failed'] = True
            checked.append(row)
            continue
        detail = snapshot.get('cards',{}).get(match[1])
        reused = bool(detail)
        if not reused and not offline:
            detail = apish.listing(match[1])
        if detail:
            original.setdefault('cards',{})[match[1]] = detail
        checked.append(row)
        if not detail:
            credits = None
            row['detail_failed'] = True
            continue
        cost = 0 if reused else detail.get('credits_used')
        credits = credits + cost if isinstance(credits,(int,float)) and isinstance(cost,(int,float)) else None
        if detail.get('closed'):
            row['closed'] = True
        elif detail.get('description'):
            row['cover'] = detail.get('cover')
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
        result['warnings'].insert(0,f'Ваша батарея: остаточная ёмкость {100-battery_wear:.2f}%. При разнице больше 10 п. п. показываем объявление отдельно.')
    result['warnings'].append(f"Поправки к базе: батарея ×{result['factors']['battery']}, диск ×{result['factors']['storage']}, внешний вид ×{result['factors']['cosmetic']}.")
    if checked:
        for rejected in result['rejected']:
            rejected['input_index'] = selected[rejected['input_index']]
        for accepted in result['accepted'] + result['alternatives']:
            accepted['input_index'] = selected[accepted['input_index']]
        result['rejected'].extend(a for a in preliminary['rejected'] if a['input_index'] not in candidates)
    if not offline and any(row.get('full_description') for row in checked):
        original['expanded'] = True
        remember(path,original)
    if reason:
        result['warnings'].insert(0,f"{reason} Использованы сохранённые объявления от {snapshot['received_at'][:16]} UTC, срок хранения 24 часа.")
    if result['accepted']:
        own = {k:v for k,v in (surface_scores or {}).items() if k in VIEW_NAMES and 1 <= v <= 5}
        if seller_photos:
            result['warnings'] = [w.replace(' Фото продавцов не проверялись.', '') for w in result['warnings']]
            for item in result['accepted']:
                code = urlsplit(item['url']).path.rstrip('/').split('_')[-1]
                card = original.get('cards',{}).get(code,{})
                item['seller_views'] = seller_surfaces(card)
            price_band(result,device,battery_wear,smart_risk,cosmetic,own)
        result['warnings'].insert(0,'Диапазон по скорректированным ценам объявлений. Надёжность низкая. Больший вес получают близкие комплектации и подтверждённое сходство состояния.' if len(result['accepted'])>1 else 'Один аналог даёт только ориентир. Рыночный диапазон неизвестен.')
        for item in result['accepted']:
            photos=item.get('seller_views',{})
            comparison = ', '.join(f"{VIEW_NAMES[k]} {photos[k]}/5 (у вас {own[k]}/5)" for k in photos if k in own)
            if seller_photos and not comparison:
                comparison = ', '.join(f"{VIEW_NAMES[k]} {v}/5" for k,v in photos.items()) or 'нет уверенной оценки'
                comparison += ', общих оценённых ракурсов нет'
            batt = 'не указана' if item['battery_health'] is None else str(item['battery_health'])+'%'
            disk = 'норма со слов продавца' if item['seller_smart']=='ok' else 'не указан'
            result['warnings'].append(f"{item['price']} ₽ → {item['comparable_rub']} ₽ с поправками. ОЗУ {item['ram_gb'] or '—'} ГБ, диск {item['storage_gb'] or '—'} ГБ. Ёмкость АКБ {batt}, SMART {disk}." + (' Фото: '+comparison+'.' if seller_photos else ''))
    if original.get('extra_query'):
        result['warnings'].append('Дополнительный запрос по модели: ' + original['extra_query'] + '. CPU и GPU проверены отдельно.')
    if extend_saved:
        added = len(original.get('cards',{}))-len(previous)
        result['warnings'].append(f'Новых карточек получено: {added}. Ранее проверенные карточки использованы повторно.')
    if extra_error:
        result['warnings'].append('Дополнительный поиск недоступен. '+extra_error)
    result['search_stats'] = dict(unique=len(original['listings']), candidates=len(candidates),
                                  opened=len(checked), pages=original.get('pages',1))
    result['warnings'].insert(1 if offline else 0,f"Уникальных объявлений: {len(original['listings'])}. Кандидатов: {len(candidates)}. Полных описаний: {sum(bool(a.get('full_description')) for a in checked)}. В расчёте: {len(result['accepted'])}. Для сравнения: {len(result['alternatives'])}.")
    if credits is not None:
        result['warnings'].append(f'Расход API.SH за расчёт: {credits} кредитов.')
    result['search_query'] = query
    return result
