"""Publish auditable O3 knot-alignment plots with exact CSV inputs and hashes."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
INPUTS = {
    "legacy":"data/ozone_resolved_2026-12-11/report.json",
    "aligned":"data/research_followup_2026-12-11/ozone-knot-aligned/report.json",
    "probe":"data/research_followup_2026-12-11/ozone-knot-diagnosis/report.json",
    "change":"data/research_followup_2026-12-11/ozone-change-diagnostic/report.json",
}
FIELDS = ["metric","series","label","x","value","threshold","source_path"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def table(reports):
    rows=[]
    def row(metric,series,label,x,value,threshold,source):
        rows.append(dict(zip(FIELDS,(metric,series,label,x,value,threshold,INPUTS[source]))))
    for family,counts in (("legacy",[76,152,304,608]),("aligned",[140,280,420,560])):
        scalar=reports[family]["height_analysis"]["O3_column_m2"]
        for i,value in enumerate(scalar["coarse_minus_fine_differences"]):
            row("absolute_total_column_difference_m2",family,f"{counts[i]}/{counts[i+1]}",counts[i+1],abs(value),scalar["difference_noise_floor"],family)
        for i,triplet in enumerate(scalar["triplets"]):
            if triplet["observed_order"] is not None:
                row("observed_order_total_column",family,"/".join(str(n) for n in counts[i:i+3]),counts[i+2],triplet["observed_order"],"",family)
    for family,values in reports["probe"]["grid_families"].items():
        for value in values:
            row("absolute_initial_probe_relative_error",family,str(value["cells"]),value["cells"],abs(value["probe_relative_error"]),"","probe")
    supplementary=reports["change"]["change_analysis"]
    for i,triplet in enumerate(supplementary.get("triplets",[])):
        if triplet["observed_order"] is not None:
            row("observed_order_signed_change","aligned_change","/".join(str(n) for n in [140,280,420,560][i:i+3]),[420,560][i],triplet["observed_order"],"","change")
    for role,values in reports["aligned"]["sensitivity_controls"].items():
        row("spatial_difference_relative_sensitivity","aligned",role,0 if role=="time-control" else 1,values["relative_change"],values["limit"],"aligned")
    return rows


def csv_bytes(rows):
    stream=io.StringIO(newline="")
    writer=csv.DictWriter(stream,fieldnames=FIELDS,lineterminator="\n")
    writer.writeheader();writer.writerows(rows)
    return stream.getvalue().encode()


def generate(output,publish=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams.update({"font.family":"DejaVu Sans","font.size":10,
        "svg.hashsalt":"keum-ozone-knots-2026-12-11","axes.spines.top":False,"axes.spines.right":False})
    reports={name:json.loads((ROOT/path).read_bytes()) for name,path in INPUTS.items()}
    rows=table(reports)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    if any((output/name).exists() for name in ("manifest.json","ozone-knot-alignment.csv","ozone-knot-alignment.png","ozone-knot-alignment.svg")):
        raise ValueError("Figure output must be new; preserve prior evidence")
    (output/"ozone-knot-alignment.csv").write_bytes(csv_bytes(rows))
    colors={"legacy":"#aa4a36","aligned":"#166b83","aligned_change":"#7957a2"}
    labels={"legacy":"Прежняя сетка","aligned":"Сетка по узлам профиля и T"}
    fig,axes=plt.subplots(2,2,figsize=(13.6,9.5))
    ax=axes[0,0]
    for family in ("legacy","aligned"):
        selected=[r for r in rows if r["metric"]=="absolute_total_column_difference_m2" and r["series"]==family]
        ax.plot([r["x"] for r in selected],[r["value"] for r in selected],"o-",color=colors[family],label=labels[family])
    floor=reports["aligned"]["height_analysis"]["O3_column_m2"]["difference_noise_floor"]
    ax.axhline(floor,color="#333333",ls="--",lw=1,label="Прежний порог разрешимости")
    ax.set_yscale("log");ax.set_xlabel("Ячеек на более мелкой сетке")
    ax.set_ylabel("Модуль межсеточной разности столба, м⁻²")
    ax.set_title("A. Полный столб O₃: величина разностей",loc="left",fontweight="bold")
    ax.legend(fontsize=8);ax.grid(alpha=.2)
    ax=axes[0,1]
    for family in ("legacy","aligned"):
        selected=[r for r in rows if r["metric"]=="absolute_initial_probe_relative_error" and r["series"]==family]
        ax.loglog([r["x"] for r in selected],[r["value"] for r in selected],"o-",color=colors[family],label=labels[family])
    ax.set_xlabel("Число ячеек");ax.set_ylabel("Относительная ошибка контрольного интеграла")
    ax.set_title("B. Проверка ∫ n(O₃) · clip(T, 218, 295) dz",loc="left",fontweight="bold")
    ax.text(.03,.04,"Начальное заданное поле;\nне наблюдательная проверка атмосферы",transform=ax.transAxes,fontsize=9)
    ax.legend(fontsize=8);ax.grid(alpha=.2,which="both")
    ax=axes[1,0]
    for metric,family,legend,style in (
            ("observed_order_total_column","legacy","Прежний полный столб","o-"),
            ("observed_order_total_column","aligned","Новый полный столб","s-"),
            ("observed_order_signed_change","aligned_change","Дополнительно: изменение C₂₀ − C₀","^--")):
        selected=[r for r in rows if r["metric"]==metric and r["series"]==family]
        if selected:
            ax.plot([r["x"] for r in selected],[r["value"] for r in selected],style,color=colors[family],label=legend)
    ax.set_xlabel("Ячеек на самой мелкой сетке тройки");ax.set_ylabel("Наблюдаемый порядок p")
    ax.set_title("C. Порядок: разные величины показаны отдельно",loc="left",fontweight="bold")
    if not reports["aligned"]["height_analysis"]["O3_column_m2"]["triplets"]:
        ax.text(.03,.04,"Порядок нового полного столба не оценён:\nсработал порог разрешимости",transform=ax.transAxes,fontsize=9)
    ax.legend(fontsize=8);ax.grid(alpha=.2)
    ax=axes[1,1]
    selected=[r for r in rows if r["metric"]=="spatial_difference_relative_sensitivity"]
    vals=[r["value"] for r in selected]
    ax.bar([0,1],vals,color=["#166b83","#6a8f3c"],width=.55)
    ax.set_xticks([0,1],["Шаг связи / 2","Допуск ODE / 10"])
    ax.set_yscale("log");ax.axhline(.1,color="#333333",ls="--",label="Неизменный предел 0,1")
    for i,value in enumerate(vals):
        ax.text(i,value*1.2,f"{value:.3g}",ha="center",va="bottom")
    ax.set_ylabel("Изменение пространственной разности / её модуль")
    ax.set_title("D. Чувствительность на 420/560 ячейках",loc="left",fontweight="bold")
    ax.legend(fontsize=8);ax.grid(alpha=.2,axis="y")
    total=reports["aligned"]["ozone_conditional_height_gate_passed"]
    combined=reports["aligned"]["ozone_height_and_controls_passed"]
    change=reports["change"]["supplementary_change_gate_passed"]
    fig.suptitle("Озон: согласование сетки с узлами исходных данных",fontsize=17,fontweight="bold",y=.985)
    footer=(f"Новый критерий полного столба: {'пройден' if total else 'не пройден'}; "
            f"с контролями: {'пройден' if combined else 'не пройден'}. "
            f"Отдельный критерий изменения C₂₀ − C₀: {'пройден' if change else 'не пройден'}.\n"
            "Прежний отрицательный результат и все пороги сохранены. GCI условен; физическая точность наблюдениями не установлена.")
    fig.text(.5,.015,footer,ha="center",va="bottom",fontsize=10)
    fig.tight_layout(rect=(0,.07,1,.95),h_pad=2.3,w_pad=2.5)
    png=output/"ozone-knot-alignment.png";svg=output/"ozone-knot-alignment.svg"
    fig.savefig(png,dpi=180,metadata={"Software":"KEUM plot_ozone_knots"})
    fig.savefig(svg,metadata={"Date":None,"Creator":"KEUM plot_ozone_knots"})
    plt.close(fig)
    manifest={"schema":"keum.ozone-knot-figure.v1","source_sha256":sha(Path(__file__)),
        "input_sha256":{path:sha(ROOT/path) for path in INPUTS.values()},
        "csv_rows":len(rows),"csv_sha256":sha(output/"ozone-knot-alignment.csv"),
        "outputs":{p.name:{"sha256":sha(p),"bytes":p.stat().st_size} for p in (png,svg)},
        "total_column_gate_passed":total,"combined_gate_passed":combined,
        "supplementary_change_gate_passed":change,"historical_negative_result_preserved":True,
        "observational_validation":False,"published_files":{}}
    if publish:
        for path in (png,svg):
            target=ROOT/"mkdocs/assets"/path.name
            if target.exists():raise ValueError("Published figure already exists")
            shutil.copyfile(path,target)
            manifest["published_files"][target.relative_to(ROOT).as_posix()]=sha(target)
    with (output/"manifest.json").open("x") as stream:
        json.dump(manifest,stream,indent=2);stream.write("\n")
    return manifest


def verify(output):
    output=Path(output);manifest=json.loads((output/"manifest.json").read_bytes())
    if manifest["source_sha256"] != sha(Path(__file__)):raise ValueError("Plot source changed")
    for path,digest in manifest["input_sha256"].items():
        if sha(ROOT/path) != digest:raise ValueError("Figure input changed")
    reports={name:json.loads((ROOT/path).read_bytes()) for name,path in INPUTS.items()}
    expected=csv_bytes(table(reports))
    actual=(output/"ozone-knot-alignment.csv").read_bytes()
    if actual != expected or hashlib.sha256(actual).hexdigest() != manifest["csv_sha256"]:raise ValueError("Figure table differs")
    for name,value in manifest["outputs"].items():
        if sha(output/name) != value["sha256"] or (output/name).stat().st_size != value["bytes"]:raise ValueError("Figure artifact changed")
    for name,digest in manifest["published_files"].items():
        if sha(ROOT/name) != digest:raise ValueError("Published figure differs")
    return manifest


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--publish",action="store_true")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args(argv)
    result=verify(args.output) if args.verify else generate(args.output,args.publish)
    print(json.dumps({"csv_rows":result["csv_rows"],"total_column_gate_passed":result["total_column_gate_passed"],
                      "supplementary_change_gate_passed":result["supplementary_change_gate_passed"]}))


if __name__=="__main__":
    main()
