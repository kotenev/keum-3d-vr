"""Generate the offline paired-budget and refinement reader."""

import csv
import json
from pathlib import Path

from experiments.persistent import read

from . import ROOT
from .balance import CSV

OUTPUT = Path("mkdocs/assets/closure-2026-12-12.html")


def render():
    with CSV.open() as f:
        rows = [
            {k: float(v) if k not in ("kind", "case") else v for k, v in r.items()}
            for r in csv.DictReader(f)
            if r["dt"] == "900"
        ]
    data = {
        "history": rows,
        "grid": read("resolution.json", ROOT)["distances"],
        "error": {k: v["aggregate"] for k, v in read("budgets.json", ROOT)["profiles"].items()},
    }
    return HTML.replace("DATA_HERE", json.dumps(data, allow_nan=False, separators=(",", ":")))


HTML = """<!doctype html>
<html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Озон и сходимость · 731–821</title>
<style>
body{margin:0;background:#f2f5f4;color:#16363d;font:16px/1.5 system-ui,sans-serif}
main{max-width:780px;margin:auto;padding:16px}article{background:white;padding:16px;margin:14px 0;border-radius:12px}
h1,h2{line-height:1.15;margin:8px 0}h2{font-size:21px}p{margin:8px 0}small{color:#48656a}
select,input{font:inherit;max-width:100%;accent-color:#086257}input{width:100%;margin:12px 0}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:right;padding:6px 1px;border-bottom:1px solid #dfe7e5}
th:first-child,td:first-child{text-align:left}svg{display:block;width:100%}.base{color:#863c13}.test{color:#086257}
@media(max-width:500px){table{font-size:14px}h1{font-size:25px}article{padding:10px}}
</style>
<main><small>CONCAVE EARTH · 12.12.2026 · ЧИСЛЕННЫЙ ОПЫТ</small>
<h1>Баланс озона и облака</h1>
<label>Геометрия <select id="kind"><option value="inverse">Внутренняя</option><option value="outside">Внешняя</option></select></label>
<article><h2>Озон в конце суток, DU</h2>
<p><strong class="base">Контроль</strong> и <strong class="test">осаждение</strong> на одной сетке. Начало опыта после 730 суток.</p>
<svg id="plot" role="img" aria-label="Глобальные столбы озона за 91 день" viewBox="0 0 360 150"></svg>
<label>Сутки <strong id="when"></strong><input type="range" min="731" max="821" value="821" id="day"></label>
<table><thead><tr><th>Величина, DU</th><th class="base">Контроль</th><th class="test">Опыт</th></tr></thead><tbody id="terms"></tbody></table>
<p id="effect"></p><small id="loss"></small></article>
<article><h2>Различия между сетками</h2>
<p>Первые 24 часа из отдельного влажного состояния. Шаг 900 с. L1 усредняет модуль разности по площади и времени.</p>
<table><thead><tr><th>Слои</th><th>Δ потока</th><th>L1 потока</th><th>L1 воды</th></tr></thead><tbody id="grid"></tbody></table>
<small>Поток на верхней границе в Вт/м². Вода в облаках с учётом льда в кг/м². Уменьшение разностей на отдельных сетках не доказывает сходимость.</small></article>
</main><script>
const data=DATA_HERE;
const el=id=>document.getElementById(id);
const fmt=(x,n=3)=>x.toFixed(n).replace(".",",");
function draw(){
  const k=el("kind").value, day=Number(el("day").value);
  const runs=["control","uptake"].map(c=>data.history.filter(r=>r.kind===k&&r.case===c));
  const [a,b]=runs.map(rows=>rows[day-731]);
  const x=i=>36+3.5*i, y=v=>130-5.2*(v-405);
  let lines=[405,415,425].map(v=>'<text x="3" y="'+(y(v)+4)+'" font-size="12">'+v+'</text><path stroke="#d7e3de" d="M36 '+y(v)+'h315"/>').join("");
  for(let i=0;i<2;i++){
    const pts=runs[i].map((r,j)=>x(j)+","+y(r.ozone)).join(" ");
    lines+='<polyline fill="none" stroke-width="2" stroke="'+(i?"#086257":"#863c13")+'" points="'+pts+'"/>';
  }
  el("plot").innerHTML=lines+'<path stroke="#16363d" stroke-dasharray="3 2" d="M'+x(day-731)+' 5v125"/><text x="35" y="146" font-size="11">731</text><text x="331" y="146" font-size="11">821</text>';
  el("when").textContent=day;
  const items=[["Столб","ozone"],["Изменение с начала","change"],["Осело с начала","cumulative"],["Химия за сутки","chemistry"]];
  el("terms").innerHTML=items.map(([t,key])=>"<tr><td>"+t+"</td><td>"+fmt(a[key])+"</td><td>"+fmt(b[key])+"</td></tr>").join("");
  el("effect").textContent="Разность столбов "+fmt(b.ozone-a.ozone)+" DU. Химия компенсировала "+fmt(b.cumulative+b.ozone-a.ozone)+" DU с начала опыта.";
  el("loss").textContent="Ошибка профиля на 821-е сутки по "+data.error.control.flights+" архивным полётам NOAA, контроль и опыт — "+["control","uptake"].map(c=>fmt(100*data.error[c][k+"_loss"],2)+" %").join(" и ")+".";
  el("grid").innerHTML=data.grid[k].vertical.map((r,i)=>"<tr><td>"+20*2**i+" → "+40*2**i+"</td><td>"+fmt(r.toa)+"</td><td>"+fmt(r.toa_l1)+"</td><td>"+fmt(r.cloud_l1,5)+"</td></tr>").join("");
}
el("kind").onchange=el("day").oninput=draw;draw();
</script></html>
"""

if __name__ == "__main__":
    with OUTPUT.open("x") as f:
        f.write(render())
