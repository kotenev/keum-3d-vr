"""Plot actual retained spectral sensitivities and NOAA minute means."""
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'data/atmosphere_v22_2026-12-09'
paths=[BASE/'spectral-campaign/report.json',BASE/'observations/time-average/summary.json']
spectral,observations=[json.loads(p.read_bytes()) for p in paths]
plt.rcParams.update({'font.family':'DejaVu Sans','svg.hashsalt':'keum-v22','font.size':10})
fig,ax=plt.subplots(1,2,figsize=(13.5,5.1),layout='constrained')
for key,label,color in [('source_tolerance_comparisons','Представление источника','#146b8c'),('transport_grid_comparisons','Сетка переноса','#b34726')]:
 values=[100*r['maximum_relative_change'] for r in spectral[key]]
 ax[0].plot([1,2,3],values,'o-',label=label,color=color,lw=2)
 for i,v in enumerate(values):ax[0].annotate(f'{v:.3f}%',(i+1,v),xytext=(0,8),textcoords='offset points',ha='center',color=color,fontsize=9)
ax[0].axhline(1,color='#666666',ls='--',label='Заранее заданный порог 1%')
ax[0].set(yscale='log',ylim=(.012,2),xticks=[1,2,3],xticklabels=['Первое','Второе','Последнее'],xlabel='Последовательные уточнения',ylabel='Максимальное изменение пяти величин, %',title='Спектральная чувствительность: оба критерия пройдены')
ax[0].grid(axis='y',alpha=.2);ax[0].legend(loc='upper right',fontsize=8)
rows=observations['cases'];x=np.arange(len(rows));w=.34
ax[1].bar(x-w/2,[r['observed_PPFD_umol_m2_s'] for r in rows],w,label='NOAA: минутное измерение',color='#315475')
ax[1].bar(x+w/2,[r['time_average']['mean'] for r in rows],w,label='Модель: среднее по 5 узлам',color='#df9851')
for i,r in enumerate(rows):ax[1].text(i,r['time_average']['mean']+35,f"+{r['relative_to_observed_percent']:.2f}%",ha='center',fontsize=9)
ax[1].set(xticks=x,xticklabels=['23.06','24.06','25.06','26.06'],ylim=(0,2300),ylabel='PPFD, мкмоль / (м²·с)',xlabel='Bondville, июнь 2020 года',title='Четыре отобранных дня: положительный остаток')
ax[1].legend(fontsize=8,loc='lower right');ax[1].grid(axis='y',alpha=.2);ax[1].set_axisbelow(True)
fig.suptitle('КЕУМ 2.2 · фактически выполненные исследования',fontsize=16)
fig.supxlabel('Численная чувствительность и сравнение с наблюдениями — разные проверки. Общая высотная сходимость не подтверждена.',fontsize=10)
out=ROOT/'mkdocs/assets';out.mkdir(exist_ok=True)
for ext in ['png','svg']:fig.savefig(out/('atmosphere-v22-results.'+ext),dpi=160,metadata={'Date':None} if ext=='svg' else {})
receipt={'inputs_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},'outputs_sha256':{str((out/('atmosphere-v22-results.'+e)).relative_to(ROOT)):hashlib.sha256((out/('atmosphere-v22-results.'+e)).read_bytes()).hexdigest() for e in ['png','svg']},'plot_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
(BASE/'figure-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
