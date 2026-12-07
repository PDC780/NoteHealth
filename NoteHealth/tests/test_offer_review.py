from datetime import date
from laptop_eval.models import Device,Comparable
from laptop_eval.pricing import estimate


def test_review_tracks_each_duplicate_row_and_recomputes_after_removal():
    device=Device('Synthetic','CPU',8,256,'SSD','GPU','City')
    def offer(**changes):
        return Comparable(**{**device.__dict__,'price':20000,'url':'https://example.org/synthetic',
            'observed_at':date.today().isoformat(),'source':'authorized_import','verified':True,**changes})
    rows=[offer(city='Other city'),offer(),offer()]
    result=estimate(device,rows)
    assert [r['input_index'] for r in result['accepted']]==[1]
    assert [r['input_index'] for r in result['rejected']]==[0,2]
    assert 'Повтор ссылки' in result['rejected'][1]['reasons']
    result=estimate(device,[rows[2]])
    assert result['accepted'][0]['input_index']==0
    assert result['rejected']==[]


def test_review_does_not_refresh_old_dates_or_verify_records():
    device=Device('Synthetic','CPU',8,256,'SSD','GPU','City')
    row=Comparable(**device.__dict__,price=20000,url='https://example.org/synthetic',
                   observed_at='2020-01-01',source='authorized_import',verified=False)
    result=estimate(device,[row])
    assert result['accepted']==[]
    assert result['rejected'][0]['input_index']==0
    assert 'Дата вне последних 60 дней' in result['rejected'][0]['reasons']
    assert 'Не проверено пользователем' in result['rejected'][0]['reasons']
