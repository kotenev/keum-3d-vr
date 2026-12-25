"""Extend the offline PR 25 page from files included in the companion package."""
import json
from pathlib import Path
from analyse import read, require

base=Path(__file__).resolve().parent
def build(src,dest):
    html=src.read_text(encoding='utf-8')
    prefix,rest=html.split('const D=',1)
    raw,tail=rest.split(';\nconst $=',1)
    data=json.loads(raw)
    require(len(data['data'])==4388,'Requires the v2 file with 4388 entries')
    extra=read(base/'extra_predictions.csv')
    keys=data['cols']
    strings=set(['uid','utc','station','target','subset','flag','observed_s'])
    def fmt(r,k):
        if k in strings:return r[k]
        digits=13 if k in ('out_s','back_s') else 7 if k in ('range_km','centre_km') else 5
        return round(float(r[k]),digits)
    data['data'].extend([[fmt(r,k) for k in keys] for r in extra])
    details={r['uid']:r for r in read(base/'diagnostics.csv')}
    additional=[ver+'_'+mode+'_m' for ver in ['de421','de440'] for mode in ('common','target')]
    for row in data['data']:
        detail=details[row[0]]
        require(row[1:5]==[detail[k] for k in keys[1:5]],'Mismatched ID')
        row.extend([round(float(detail[k]),6) for k in additional])
    keys.extend(additional)
    require(len(set(row[0] for row in data['data']))==len(data['data'])==len(details)==5103,'Coverage')
    html=prefix+'const D='+json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')+';\nconst $='+tail
    def edit(old,new):
        nonlocal html
        if html.count(old)!=1:
            raise ValueError('Template drift '+old[:60])
        html=html.replace(old,new)
    edit('4 388 наблюдений','5 103 наблюдения')
    edit('LLR 02','LLR 02+')
    edit('KEUM · Лазерная дальнометрия Луны','KEUM · Лазерная дальнометрия Луны · 5 103 точки')
    edit('<select id="subset">','<select id="subset"><option value="extra">Грасс · 2024–2025</option><option value="clean">Все без флагов</option><option value="extra_flagged">EDC · 2024–2025 · флаги</option>')
    edit("v=='apollo'?r.uid.startsWith('NP-'):r.subset==v", "v=='clean'?!r.flag:v=='apollo'?r.uid.startsWith('NP-'):r.subset==v")
    edit('</style>', 'th,td{padding:3px 4px}th{font-size:12px;color:var(--faint)}tbody tr:nth-child(even){background:#152737} @media(max-width:540px){th,td{font-size:11px;padding:4px 2px}th{white-space:normal}} </style>')
    edit('EDC · отдельно','EDC · 2026 · флаги')
    edit('<option value="de421_light_m">','''<option value="de421_common_m">DE421 · общая поправка</option><option value="de421_target_m">DE421 · по отражателю</option>
<option value="de440_common_m">DE440 · общая поправка</option><option value="de440_target_m">DE440 · по отражателю</option><option value="de421_light_m">''')
    edit('Отдельно показана 21 запись с предупреждением EDC или кодом H3 = 1.','Отдельно показаны 114 точек с предупреждениями EDC или кодом H3 = 1. В сеансе EDC 1030930 первая пара строк совпала по времени отправки до 1 мкс, времени возврата и числу отражений. Она учтена один раз.')
    edit('filter(\'NP-3258\',\'subset\');',"""filter('EDC-1030930-1','subset');""")
    edit('<canvas id="chart"', '''<p class="small" id="method" style="margin-bottom:14px"></p>
<canvas id="chart"''')
    edit("const q=.95*(n-1)", """const experimental=key.includes('common')||key.includes('target');
 const info=$('subset').value;
 const flagMessage=info=='clean'?'Объединены точки подбора и проверки. В среднем доминирует APOLLO. ':info.includes('flagged')?'Отмеченные точки. В основные оценки не входят. ':info=='extra'?'Грасс, 67 дат UTC. Из 622 точек 616 получены в 2025 году. ':'';
 txt('method',flagMessage+(experimental?'Эксперимент. Из остатка вычтена медиана APOLLO 2006–2015 '+(key.includes('target')?'для этого отражателя. ':'для всех отражателей. ')+(info=='early'||info=='apollo'||info=='clean'?'Выборка включает данные подбора. ':'')+'Карточка показывает исходный расчёт.':'Карточка наблюдения и орбита используют исходные расчёты без эмпирического сдвига.'));
 const q=.95*(n-1)""")
    edit('<div class="foot">','''<section class="panel" style="margin-top:16px"><div class="over mint">Дополнительная проверка</div><h2>Работают ли поправки на другой станции?</h2>
<p class="sub">Смещения оценены по 2 766 точкам Apache Point 2006–2015 годов. Для сравнения выберите Грасс и меняйте модель на графике. В таблице приведена средняя абсолютная ошибка в сантиметрах для полных выборок без флагов. N — число точек. Фильтры над графиком не меняют эту таблицу.</p>
<div style="overflow:auto;margin-top:12px"><table style="width:100%;font-size:13px;border-spacing:0 6px;text-align:right">
<thead><tr><th style="text-align:left">Период</th><th>N</th><th>База</th><th>Общая</th><th>По отражателю</th></tr></thead>
<tbody id="transfer"></tbody></table></div>
<p class="sub">Данные Грасса включают четыре отражателя. Для «Лунохода-1» ошибка DE440 выросла с 12,07 до 12,56 см. Единой гарантии улучшения нет. Результат по отдельным целям и годам чувствителен к составу выборки.</p>
<details><summary>Из чего получается расхождение DE440 и DE421</summary>
<p>На 1 530 контрольных точках различие прогнозов в среднем равно +36,40 см. Для геометрического пути к условному центру Луны разность равна −21,99 см. Переход к конкретному отражателю добавляет +58,39 см к этой разности. Это разложение двух расчётов по одной и той же выборке. Лазер до центра Луны не доходит.</p>
<p>Самый заметный выброс, NP-3495 от 3 мая 2018 года, остаётся в расчёте. В архивной версии UCSD у этого момента нет соответствующей строки. Изменение состава выпусков и низкий сигнал сами по себе не объясняют причину отклонения.</p></details>
</section>
<div class="foot">''')
    edit('function xy(r,k)', '''for(const [id,title] of [['late','2016–2020'],['extra','2024–2025'],['edc','2026']]){
 const s=ALL.filter(r=>r.subset==id);
 for(const v of ['de421','de440']){
  const tr=document.createElement('tr');
  tr.innerHTML='<td style="text-align:left">'+title+' · '+v.toUpperCase()+'</td><td>'+fmt(s.length,0)+'</td>'+['_m','_common_m','_target_m'].map(k=>'<td>'+fmt(s.reduce((a,r)=>a+Math.abs(r[v+k]),0)*100/s.length,2)+'</td>').join('');
  $('transfer').append(tr)
 }
}
function xy(r,k)''')
    edit("fmt(n,0)+' точек", "fmt(n,0)+' '+(n%10==1&&n%100!=11?'точка':n%10>=2&&n%10<=4&&!(n%100>=12&&n%100<=14)?'точки':'точек')+'")
    edit('Данные и алгоритмы &nbsp;', 'Данные и алгоритмы &nbsp; <a href="https://edc.dgfi.tum.de/en/data/npt2/1030930/">Сеанс 1030930</a> &nbsp; / &nbsp; <a href="https://tmurphy.physics.ucsd.edu/apollo/160912e_apollo_np2.txt">Архив UCSD</a> &nbsp; / &nbsp;')
    dest.write_text(html,encoding='utf-8')


if __name__=='__main__':
    import sys
    build(Path(sys.argv[1]),Path(sys.argv[2]))
