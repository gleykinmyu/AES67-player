"""Render figures from the archived measurements, no audio needed."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
base=Path("results")
if (base/"amd64").exists():base=base/"amd64"
def rows(file,root=base):
    with (root/(file+".csv")).open() as f:return list(csv.DictReader(f))
colors=dict(zip("NHSABCDP",["#8b949e","#94a3b8","#b67832","#115e59","#045bc0","#c34349","#8439b2","#009179"]))
plt.rcParams.update({"font.size":10,"figure.facecolor":"#f7f9fc","axes.spines.top":False,"axes.spines.right":False,"axes.grid":True,"grid.alpha":.19,"axes.titleweight":"bold"})
def plot(ax,table,field,x,y,label,color,**where):
    data=[(float(r[x]),float(r[y])) for r in table if r[field]==label and all(r[k]==v for k,v in where.items())]
    if data:ax.plot(*zip(*sorted(data)),label=label,color=color,lw=1.6)
def save(fig,name):
    fig.tight_layout(pad=1.7);fig.savefig(base/(name+".png"),dpi=150);plt.close(fig)
fig,axes=plt.subplots(2,2,figsize=(11,7))
s=rows("static")
for ax,key,title in zip(axes.flat,["output_db","gr_db","output_db","deviation_db"],["Выход, dBFS","Снижение усиления, дБ","Переход к ограничению, dBFS","Отклонение от линейной передачи, дБ"]):
    for m in "NHSABCDP":plot(ax,s,"mode","input_db",key,m,colors[m])
    ax.set_title(title,loc="left");ax.set_xlabel("Вход, dBFS")
axes[1,0].set(xlim=(-6,1),ylim=(-6,0));axes[1,1].set(xlim=(-6,1),ylim=(-3,.2))
axes[0,0].legend(ncol=4)
save(fig,"transfer")
fig,axes=plt.subplots(2,2,figsize=(11,7))
s=rows("transients")
for m in "ABCDP":
    for ax in axes[0]:plot(ax,s,"mode","ms","gain",m,colors[m],test="pulse")
    plot(axes[1,0],rows("wave"),"mode","sample","value",m,colors[m])
    q=sorted((float(r["hz"]),float(r["db"])) for r in rows("spectrum") if r["mode"]==m and r["tone_hz"]=="1000")
    axes[1,1].scatter(*zip(*q),s=12,label=m,color=colors[m])
axes[0,0].set(title="Атака, импульс ×4",xlim=(-6,5),xlabel="Время, мс",ylabel="Коэффициент")
axes[0,1].set(title="Восстановление",xlim=(0,700),xlabel="Время, мс")
axes[1,0].set(title="Синус 1 кГц при +6 dBFS",xlabel="Отсчёт",ylabel="Выход")
axes[1,1].set(title="40 сильнейших линий FFT на вариант",xlabel="Частота, Гц",ylabel="dBFS",ylim=(-140,5))
axes[0,1].legend(ncol=3)
save(fig,"time-frequency")
fig,ax=plt.subplots(figsize=(9,3.5))
for m in ("linear","db","sine","miniaudio","lsp"):plot(ax,rows("duck"),"kind","ms","gain",m,None)
ax.set(title="Приглушение одного маршрута",xlabel="Время, мс",ylabel="Коэффициент")
ax.legend(ncol=3);save(fig,"fades")
fig,axes=plt.subplots(2,2,figsize=(11,7))
arm=base.parent/"aarch64"
for root,name,c in [(base,"WSL2","#005db1"),(arm,"Pi 5","#00806e")]:
    if not (root/"load.csv").exists():continue
    t=rows("load",root)
    labels=[r["sources"]+"→"+r["channels"]+" / "+r["workers"] for r in t]
    for ax,key in zip(axes[0],["cpu_pct","p99_us"]):
        ax.plot(labels,[float(r[key]) for r in t],"o-",label=name,color=c)
        ax.tick_params(axis="x",rotation=30)
axes[0,0].set_title("CPU, % одного ядра");axes[0,1].set_title("P99 расчёта блока, мкс")
for ax in axes[0]:ax.legend();ax.set_xlabel("Источники → выходы / декодирующие потоки")
t=rows("soak-2")
for ax,key,label in zip(axes[1],["maxrss_kib","p999_us"],["Максимум RSS с начала, МиБ","P99,9 за минуту, мкс"]):
    ax.plot([float(r["seconds"])/60 for r in t],[float(r[key])/(1024 if key=="maxrss_kib" else 1) for r in t],color="#005db1")
    ax.set_title(label);ax.set_xlabel("WSL2, мин")
save(fig,"resources")
