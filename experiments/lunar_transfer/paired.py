"""Station-day differential laser ranging. Python 3.10+, no network or third-party modules."""
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from statistics import median, fmean
from math import isfinite

MODELS = ('de421','de440')
FOCUS = 'NP-3495'
M_PER_S = Decimal(149896229)


def stats(v):
    x = list(v)
    if not x:
        return {'n':0}
    a = sorted(map(abs,x))
    return dict(n=len(x), bias_m=fmean(x), median_m=median(x), positive=sum(y>0 for y in x),
                negative=sum(y<0 for y in x), mae_m=fmean(a), median_abs_m=median(a), max_abs_m=a[-1])


def analyze(source, dest):
    days = defaultdict(list)
    ids = set()
    mismatch = 0.
    with source.open(encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            t = datetime.fromisoformat(row['utc'])
            if t.utcoffset() is None or row['uid'] in ids:
                raise ValueError('Naive epoch or duplicate ID')
            ids.add(row['uid'])
            row['instant'] = t.astimezone(timezone.utc)
            for m in MODELS:
                # Derive O-C anew from times, preserving all decimal digits in the input.
                row[m] = float((Decimal(row['observed_s'])-Decimal(row[m+'_corrected_s']))*M_PER_S)
                e = float(row[m+'_m'])
                if not isfinite(e) or not isfinite(row[m]) or abs(row[m]-e) > 1e-6:
                    raise ValueError('Inconsistent time and range residuals '+row['uid'])
                mismatch=max(mismatch,abs(row[m]-e))
            days[row['station'],row['instant'].date().isoformat()].append(row)

    pairs, daily = [], []
    for (station,day), rows in sorted(days.items()):
        rows.sort(key=lambda r:r['instant'])
        if len(set(r['target'] for r in rows))<2:
            continue
        if any(bool(r['flag']) != (r['subset']=='flagged') for r in rows):
            raise ValueError('Flag mismatch')
        clean=[r for r in rows if not r['flag']]
        used = set()
        candidates=[]
        for a,b in zip(rows,rows[1:]):
            dt=(b['instant']-a['instant']).total_seconds()
            if dt<=0 or dt>=600 or a['target']==b['target'] or a['wavelength_nm']!=b['wavelength_nm']:
                continue
            if a['flag'] or b['flag'] or a['subset']!=b['subset']:
                continue
            selected = not ({a['uid'],b['uid']} & used)
            if selected:
                used.update([a['uid'],b['uid']])
            item=dict(station=station,day=day,subset=a['subset'],wave_nm=a['wavelength_nm'],
                      first=a['uid'],second=b['uid'],utc_a=a['utc'],utc_b=b['utc'],gap_s=dt,
                      target_a=a['target'],target_b=b['target'],selected=int(selected))
            for m in MODELS:
                item[m+'_a_m']=a[m]
                item[m+'_b_m']=b[m]
                item[m+'_delta_m']=b[m]-a[m]
                item[m+'_delta_ns']=item[m+'_delta_m']*1e9/float(M_PER_S)
            candidates.append(item)
        pairs.extend(candidates)
        selected=[p for p in candidates if p['selected']]
        daily.append(dict(station=station,date=day,total=len(rows),clean=len(clean),
                   clean_targets=len(set(r['target'] for r in clean)),candidates=len(candidates),
                   n_pairs=len(selected),raw={m:stats(r[m] for r in clean) for m in MODELS},
                   paired={m:stats(p[m+'_delta_m'] for p in selected) for m in MODELS}))
        if any(r['uid']==FOCUS for r in rows):
            i = next(i for i,r in enumerate(rows) if r['uid']==FOCUS)
            prev,focus,nxt=rows[i-1:i+2]
            w=(focus['instant']-prev['instant'])/(nxt['instant']-prev['instant'])
            detail=dict(epoch=focus['utc'],station=station,target=focus['target'],
                        before=prev['uid'],after=nxt['uid'],models={})
            for m in MODELS:
                jump=focus[m]-((1-w)*prev[m]+w*nxt[m])
                others=[r for r in clean if r['uid']!=FOCUS and r['target']==focus['target']]
                detail['models'][m]=dict(oc_m=focus[m],oc_ns=focus[m]*1e9/float(M_PER_S),
                     minus_prev_m=focus[m]-prev[m],minus_next_m=focus[m]-nxt[m],
                     above_linear_neighbors_m=jump, other_same_target_m={r['uid']:r[m] for r in others})
    chosen=[p for p in pairs if p['selected']]
    if len({p[k] for p in chosen for k in ('first','second')})!=2*len(chosen):
        raise ValueError('Repeated observation')
    def aggregate(group):
        result={}
        for m in MODELS:
            blocks=defaultdict(list)
            for p in group:
                blocks[p['station'],p['day']].append(p[m+'_delta_m'])
            out=dict(raw=stats(p[m+k] for p in group for k in ('_a_m','_b_m')),
                     difference=stats(p[m+'_delta_m'] for p in group),
                     without_focus=stats(p[m+'_delta_m'] for p in group if FOCUS not in (p['first'],p['second'])))
            if blocks:
                out.update(station_days=len(blocks),day_weighted_bias_m=fmean(fmean(v) for v in blocks.values()),
                           day_weighted_mae_m=fmean(fmean(map(abs,v)) for v in blocks.values()))
            result[m]=out
        return result
    groups=defaultdict(list)
    for p in chosen:
        a,b=sorted((p['target_a'],p['target_b']))
        groups[a+' minus '+b].append((p,1 if p['target_b']==a else -1))
    summary=dict(input_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),input_rows=len(ids),
        max_time_vs_range_discrepancy_m=mismatch,multiple_target_station_days=len(daily),
        multiple_clean_station_days=sum(d['clean_targets']>=2 for d in daily),
        days_used=sum(d['n_pairs']>0 for d in daily),eligible=len(pairs),disjoint=len(chosen),
        selected=aggregate(chosen),all_overlapping=aggregate(pairs),
        by_subset={k:aggregate([p for p in chosen if p['subset']==k]) for k in ('early','late','edc')},
        oriented_target_contrasts_m={k:{m:stats(sign*p[m+'_delta_m'] for p,sign in g) for m in MODELS}
                                     for k,g in sorted(groups.items())},focus=detail,daily=daily)
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'paired.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    with (dest/'paired.csv').open('w',encoding='utf-8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(pairs[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(pairs)
    lines=['# Дифференциальная проверка лунной дальнометрии','',
        'Запуск из каталога со скриптом — `python3 paired.py /path/to/residuals.csv output`.',
        '',f"Проверено {len(ids)} измерений времени. Для {len(daily)} сочетаний станции и даты UTC с несколькими отражателями в paired.json сохранены суточные итоги, включая даты без подходящей пары. У {summary['multiple_clean_station_days']} из них несколько отражателей без флагов.",
        '',f"В paired.csv вошли {len(pairs)} пар соседних наблюдений с разными отражателями на одной станции и длине волны, в одну дату и выборку при интервале строго меньше 600 с. Строки с флагами исключены. При последовательном отборе число непересекающихся пар составило {len(chosen)} (selected=1) в {summary['days_used']} группах «станция — дата».",
        '', 'Остаток O−C = (наблюдаемое время − расчётное время) × c/2 в метрах. Положительный знак означает более поздний возврат. Разность равна второму остатку минус первый. Общая постоянная добавка сокращается. В JSON отдельно приведены контрасты в фиксированном порядке отражателей.',
        '', '| Модель | Среднее O−C, м | Среднее разности, м | MAE разности, м | Медиана модуля, м | MAE без пары NP-3495, м |',
        '|---|---:|---:|---:|---:|---:|']
    for m,s in summary['selected'].items():
        d=s['difference']
        lines.append(f"| {m.upper()} | {s['raw']['bias_m']:+.4f} | {d['bias_m']:+.4f} | {d['mae_m']:.4f} | {d['median_abs_m']:.4f} | {s['without_focus']['mae_m']:.4f} |")
    lines+=['','## NP-3495 · 03.05.2018 · Apollo 14','']
    for m,s in detail['models'].items():
        lines.append(f"- {m.upper()} даёт {s['oc_m']:+.3f} м ({s['oc_ns']:+.3f} нс). Превышение над линейной интерполяцией остатков NP-3494 и NP-3496 равно {s['above_linear_neighbors_m']:.3f} м.")
    lines+=['','Выброс сохраняется после удаления локального сдвига. Соседи относятся к разным отражателям, поэтому причина не установлена. Основная оценка сохраняет выброс.',
    '', 'Пары не используют строку повторно, но могут иметь общие условия наблюдения и ошибки эфемерид. В JSON приведены также оценки с равными весами для каждой группы «станция — дата» и чувствительность к перекрытию. Разности сохраняют дрейф, ошибки отражателей и изменения среды. Это описательная статистика без вывода о значимости. Вычисление проверяет экспортированные времена, отдельного пересчёта ядер JPL нет.']
    (dest/'README_paired_RU.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('\n'.join(lines))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path)
    cli.add_argument('dest',type=Path)
    args=cli.parse_args()
    analyze(args.source,args.dest)
