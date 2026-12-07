from datetime import date
from html.parser import HTMLParser
import pytest
from laptop_eval.models import Device,Comparable
from laptop_eval.pricing import estimate
from laptop_eval.report import make_report
from laptop_eval.print_report import as_html,source_link


def report(offers=True):
    device=Device('Synthetic Test','CPU',8,256,'SSD','GPU','City')
    rows=[Comparable(**device.__dict__,price=20000,url='https://example.org/synthetic',
                     observed_at=date.today().isoformat(),source='authorized_import',verified=True)] if offers else []
    return make_report(device,estimate(device,rows,0,'ok','good'),{},[],'good','Synthetic fixture',battery_wear=0,smart_risk='ok')


def test_price_report_contains_sources_and_limits():
    html=as_html(report())
    assert '20 000 ₽' in html
    assert 'https://example.org/synthetic' in html
    assert 'Принятые аналоги (1)' in html
    assert 'не гарантирует продажу' in html
    assert '@media print' in html and 'Ctrl+P' in html


def test_report_without_data_does_not_invent_price():
    html=as_html(report(False))
    assert 'Недостаточно данных — цена не рассчитана' in html
    assert 'Рекомендуемый ориентир:' not in html


def test_user_text_is_not_html():
    data=report();attack='<script>alert(1)</script><img src=x onerror=alert(2)>'
    data['device']['model']=attack
    data['confirmed_condition']['defects']=attack
    data['advertisement']=attack
    html=as_html(data)
    assert '&lt;script&gt;' in html
    class Check(HTMLParser):
        def handle_starttag(self,tag,attrs):
            assert tag not in ('script','img','iframe')
            assert not any(key.startswith('on') for key,value in attrs)
    Check().feed(html)


@pytest.mark.parametrize('url',['javascript:alert(1)','data:text/html,test','https://user:password@example.org'])
def test_untrusted_link_not_clickable(url):
    assert '<a ' not in source_link(url)


def test_agent_and_rejected_evidence_visible():
    data=report();data['pricing']['agent']={'applied':True,'model':'Synthetic model','message':'Synthetic advice',
        'explanations':['Only fixture evidence'],'evidence':[{'id':'A1','url':'https://example.org/synthetic'}]}
    data['pricing']['formula_recommended']=20000
    data['pricing']['rejected']=[{'url':'https://example.org/old','reasons':['Дата вне последних 60 дней']}]
    html=as_html(data)
    assert 'Synthetic model' in html and 'Первоначальный ориентир' in html
    assert 'Отклонённые аналоги (1)' in html and 'Дата вне последних 60 дней' in html
