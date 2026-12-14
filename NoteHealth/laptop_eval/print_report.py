"""Standalone, escaped, print-friendly HTML; no scripts or external resources."""
from html import escape
from urllib.parse import urlsplit


def text(value):
    return escape('Не указано' if value is None else str(value), quote=True)


def money(value):
    return text(f'{value:,.0f}'.replace(',', ' ')+' ₽')


def source_link(url):
    try:
        parts=urlsplit(url)
        valid=parts.scheme in ('http','https') and parts.hostname and not parts.username and not parts.password
    except (ValueError,TypeError,AttributeError):
        valid=False
    return f'<a href="{text(url)}" rel="noreferrer noopener">{text(url)}</a>' if valid else text(url)


def table(headers, rows):
    return '<table><thead><tr>'+''.join('<th>'+text(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join(
        '<tr>'+''.join('<td>'+cell+'</td>' for cell in row)+'</tr>' for row in rows)+'</tbody></table>'


def bullets(items):
    return '<ul>'+''.join('<li>'+text(item)+'</li>' for item in items)+'</ul>'


def as_html(report):
    d,p,c=report['device'],report['pricing'],report['confirmed_condition']
    risk={'unknown':'Не определён','ok':'Явных признаков риска в прочитанных показателях нет',
          'warning':'Есть признаки риска','critical':'Критические признаки'}
    cosmetic={'unknown':'Не оценено','good':'Хорошее','minor':'Мелкие следы использования',
              'moderate':'Заметные царапины/сколы','severe':'Сильные повреждения'}
    price=p['range']
    blocks=['<!doctype html><html lang="ru"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">',
        '<title>NoteHealth · '+text(d['model'])+'</title>',
        '''<style>
body{font:15px/1.5 system-ui,sans-serif;color:#173047;max-width:1000px;margin:32px auto;padding:0 20px;overflow-wrap:anywhere}
h1{font-size:30px}h2{font-size:21px;border-bottom:1px solid #b8c8d0;padding-bottom:7px;margin-top:30px}
h3{font-size:17px}a{color:#006d72;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse;table-layout:fixed;margin:14px 0}
th,td{text-align:left;vertical-align:top;padding:9px;border-bottom:1px solid #d5dfe5;overflow-wrap:anywhere}
th{background:#edf4f7}.price{font-size:26px;font-weight:700}.note{background:#fff3d4;padding:12px;border-radius:8px}
.multiline{white-space:pre-wrap;overflow-wrap:anywhere}.subtle{color:#516777}.screen-only{border:1px solid #b8c8d0;padding:12px}
@page{size:A4;margin:16mm}@media print{body{margin:0;padding:0;font:10pt/1.45 sans-serif;max-width:none}.screen-only{display:none}h1{font-size:20pt}h2{font-size:14pt;break-after:avoid}h3{break-after:avoid}thead{display:table-header-group}tr{break-inside:avoid}th,td{padding:5px}.price{font-size:18pt}a{color:inherit;text-decoration:none}.note{background:none;border-left:3px solid #aaa}}
</style></head><body>''',
        '<p class="screen-only">Автономная копия отчёта. Для печати или сохранения в PDF нажмите Ctrl+P и выберите нужный принтер. Данные не обновляются автоматически.</p>',
        '<h1>Оценка ноутбука · NoteHealth</h1>',
        '<p class="subtle">Сформирован: '+text(report['created_at'])+'</p>',
        '<p>'+text(report['market_provenance'])+'</p>',
        '<h2>Цена и основания</h2>']
    if price:
        blocks += ['<p class="price">'+money(price['low'])+' — '+money(price['high'])+'</p>',
            '<p>Рекомендуемый ориентир: <strong>'+money(price['recommended'])+'</strong>.</p>',
            '<p>Медиана нормализованных цен: '+money(p['baseline'])+'. Принято аналогов: '+text(len(p['accepted']))+
            '. Уверенность расчётного правила: '+text(p['confidence'])+'. Диапазон не является статистическим доверительным интервалом.</p>']
    else:
        blocks.append('<p class="price">Недостаточно данных — цена не рассчитана</p>')
    blocks.append(table(['Поправка','Множитель'],[[text(label),'× '+text(p['factors'][key])] for key,label in
        [('battery','Батарея'),('storage','Накопитель'),('cosmetic','Внешнее состояние'),('total','Совокупная поправка')]]))
    blocks += ['<p>Коэффициенты учебные, не обучены на рынке. Нормализация конфигурации отражена в таблице аналогов.</p>',bullets(p['warnings']),
        '<h2>Характеристики и состояние</h2>',table(['Показатель','Значение'],[
            [text(label),text(d[key])] for key,label in [('model','Модель'),('cpu','Процессор'),('gpu','Графика'),
            ('ram_gb','RAM, ГБ'),('storage_gb','Накопитель, ГБ'),('storage_type','Тип накопителя'),('city','Город')]]),
        '<p>Внешнее состояние: '+text(cosmetic[c['cosmetic']])+'. Износ батареи: '+
        (text(c['battery_wear'])+'%' if c['battery_wear'] is not None else 'не определён')+'. SMART: '+text(risk[c['smart_risk']])+'.</p>',
        '<p class="multiline">Замечания владельца: '+text(c['defects'] or 'Не указаны; требуется осмотр.')+'</p>',
        '<h2>Исходная диагностика</h2><p>'+text(report.get('diagnostic_provenance','Не приложена'))+'</p>']
    diag=report['diagnostics']
    for i,battery in enumerate(diag.get('batteries',[]),1):
        blocks += ['<h3>Батарея '+str(i)+'</h3>',table(['Показатель','Значение'],[
            ['Паспортная ёмкость',text(battery.get('design_capacity'))],['Полная ёмкость',text(battery.get('full_charge_capacity'))],
            ['Единица',text(battery.get('unit'))],['Потеря ёмкости, %',text(battery.get('wear_percent'))],['Источник',text(battery.get('source'))]])]
    for i,disk in enumerate(diag.get('smart',[]),1):
        blocks += ['<h3>Накопитель '+str(i)+' · '+text(disk.get('model'))+'</h3><p>'+text(risk.get(disk.get('risk'),'Не определён'))+'</p>',
                   bullets(disk.get('reasons',[])+disk.get('warnings',[]))]
    blocks += [bullets(diag.get('assessment',{}).get('missing',[])+diag.get('assessment',{}).get('actions',[])),
        '<h2>Фото и ИИ цены</h2>']
    vision=report.get('vision')
    blocks.append('<p>'+('Подтверждённый владельцем балл фотоанализа: '+text(vision['score'])+'/5. '+text(vision.get('note',''))
                         if vision else 'Результат фотомодели не приложен; косметическое состояние указано владельцем.')+'</p>')
    agent=p.get('agent',{})
    blocks.append('<p>'+text(agent.get('message','ИИ цены не использовался.'))+'</p>')
    if agent.get('applied'):
        blocks += ['<p>Модель: '+text(agent.get('model'))+'. Первоначальный ориентир формулы: '+money(p['formula_recommended'])+'</p>',
                   bullets(agent.get('explanations',[]))]
        blocks.append(table(['Ссылка ИИ на аналог','Источник'],[[text(e['id']),source_link(e['url'])] for e in agent.get('evidence',[])]))
    blocks.append('<h2>Принятые аналоги ('+str(len(p['accepted']))+')</h2>')
    if p['accepted']:
        blocks.append(table(['Аналог и источник','Цена, ₽','Нормализация','Дата получения / проверки'],[
            [text(a['model'])+'<br>'+text(a['cpu'])+' / '+text(a['gpu'])+'<br>RAM '+text(a['ram_gb'])+' ГБ; '+text(a['storage_type'])+' '+text(a['storage_gb'])+' ГБ<br>'+source_link(a['url']),
             money(a['price']),'× '+text(a['configuration_factor'])+'<br>'+money(a['adjusted_price']),text(a['observed_at'])] for a in p['accepted']]))
    else:
        blocks.append('<p>Нет подходящих аналогов.</p>')
    blocks.append('<h2>Отклонённые аналоги ('+str(len(p['rejected']))+')</h2>')
    if p['rejected']:
        blocks.append(table(['Источник','Причины исключения'],[[source_link(a['url']),bullets(a['reasons'])] for a in p['rejected']]))
    else:
        blocks.append('<p>Нет отклонённых записей.</p>')
    blocks += ['<h2>Черновик объявления</h2><div class="multiline">'+text(report['advertisement'])+'</div>',
               '<h2>Фото для проверки и объявления</h2>',bullets(report['photo_checklist']),
               '<p class="note">Проверьте сведения перед публикацией. Оценка цены не подтверждает исправность ноутбука и не гарантирует продажу за указанную сумму.</p></body></html>']
    return ''.join(blocks)
