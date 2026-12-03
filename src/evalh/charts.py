"""Export the four §11 figures from the adjudicated tables."""
import os
import tempfile
os.environ.setdefault("MPLCONFIGDIR",os.path.join(tempfile.gettempdir(),"box-eval-mpl"))
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np

from .analysis import MODELS,NAMES
from .dataset import RESULTS,JUDGE_LABEL,CE_LABEL

COLORS=dict(zip(MODELS,["#304a81","#b54c14","#00796b","#913d79","#55418f"]))
SHORT=dict(zip(MODELS,["Fable","Neon","Sonnet","Kimi","DeepSeek"]))


def charts(head,types):
    out=RESULTS/"charts";out.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({"font.size":10,"axes.spines.top":False,"axes.spines.right":False,
                         "figure.facecolor":"white","savefig.facecolor":"white","axes.axisbelow":True})
    def save(fig,name,footer):
        fig.text(.025,.013,footer,fontsize=8,color="#424242")
        fig.savefig(out/(name+".png"),dpi=180,bbox_inches="tight",pad_inches=.15)
        plt.close(fig)
    def labels(fig):
        handles=[Line2D([0],[0],marker="o",linestyle="",color=COLORS[m],label=SHORT[m]) for m in MODELS]
        handles+=[Line2D([0],[0],marker=k,linestyle="",color="#444",label=l) for k,l in (("o","A: full text"),("^","B: tools"))]
        fig.legend(handles=handles,loc="lower center",ncol=7,bbox_to_anchor=(.5,.04),frameon=False)
    fig,axes=plt.subplots(2,3,figsize=(12.4,7.8));fig.subplots_adjust(hspace=.62,wspace=.32,bottom=.17,top=.88)
    fig.suptitle("Real pilot, n = 8 clean filings and 8 peer questions\nGeneration cost per successful item",fontsize=16)
    for ax,g in zip(axes.flat,("Reported","Derived","Disclosure-dependent","Peer","Note")):
        group=[r for r in types if r["category"]==g]
        for r in group:
            if r["cost_per_success"] is None or r["success"] is None:continue
            y=100*r["success"];x=r["cost_per_success"]
            ax.errorbar(x,y,yerr=[[max(0,y-100*r["ci_low"])],[max(0,100*r["ci_high"]-y)]],
                        marker="o" if r["condition"]=="A" else "^",color=COLORS[r["model"]],
                        capsize=2,ms=5,lw=.9,alpha=.85)
        ax.set(xscale="log",ylim=(-4,104),title=g,xlabel="USD per success · log scale",ylabel="Success (%)")
        ax.axhline(80,color="#777",ls="--",lw=.8);ax.grid(axis="y",alpha=.18)
    axes.flat[-1].axis("off")
    labels(fig);save(fig,"cost_success_frontier","95% two-stage bootstrap intervals. Rows without a success have no finite cost per success. Judge: "+JUDGE_LABEL+".")
    fig,axes=plt.subplots(1,3,sharey=True,figsize=(12.8,5))
    fig.subplots_adjust(bottom=.25,top=.77,wspace=.13)
    for ax,category in zip(axes,("Numeric fields","Peer","Note")):
        for i,c in enumerate(("A","B")):
            src=head if category=="Numeric fields" else [r for r in types if r["category"]==category]
            metric="confident_error_rate" if category=="Numeric fields" else "confident_error"
            group=[next(r for r in src if r["model"]==m and r["condition"]==c) for m in MODELS]
            y=np.array([r[metric] for r in group])*100
            lo=np.array([r["ce_ci_low"] for r in group])*100;hi=np.array([r["ce_ci_high"] for r in group])*100
            ax.errorbar(np.arange(5)+(i-.5)*.22,y,yerr=[np.maximum(0,y-lo),np.maximum(0,hi-y)],
                        fmt="o" if i==0 else "^",color=("#314f7e","#cd763d")[i],label=c,capsize=3)
        ax.axhline(5,color="#555",linestyle="--",linewidth=1)
        ax.set_xticks(np.arange(5),[SHORT[m] for m in MODELS],rotation=28)
        ax.set_ylim(-3,103);ax.set_title(category)
    axes[0].set_ylabel("Confident-error rate (%)");axes[0].legend(title="Condition",frameon=False)
    fig.suptitle("Real pilot, n = 128 numeric fields, 8 peer items and 8 notes per condition and model")
    save(fig,"confident_error_rates","95% clustered intervals on scoreable cases. Confident errors: "+CE_LABEL+".\nJudge: "+JUDGE_LABEL+".")
    fig,axes=plt.subplots(1,2,sharey=True,figsize=(10.5,4.8));fig.subplots_adjust(bottom=.23,top=.78)
    for ax,c in zip(axes,("A","B")):
        x=np.arange(5);g=[next(r for r in head if r["model"]==m and r["condition"]==c) for m in MODELS]
        ax.bar(x-.17,[100*r["field_success"] for r in g],.34,color="#3c6488",label="Fields")
        ax.bar(x+.17,[100*r["zero_rework_rate"] if r["zero_rework_rate"] is not None else np.nan for r in g],.34,color="#cc8147",label="Zero rework")
        ax.set_xticks(x,[SHORT[m] for m in MODELS],rotation=20);ax.set_ylim(0,105);ax.set_title("Condition "+c)
    axes[0].set_ylabel("Success (%)");axes[1].legend(frameon=False)
    fig.suptitle("Real pilot, n = 8 clean snapshots per model and condition\nField accuracy and usable snapshots",fontsize=15)
    save(fig,"zero_rework_gap","Unresolved note decisions are excluded when they leave snapshot success unknown. Judge: "+JUDGE_LABEL+".")
    fig,axes=plt.subplots(1,5,sharey=True,figsize=(13.4,4.8));fig.subplots_adjust(bottom=.23,top=.78)
    for ax,m in zip(axes,MODELS):
        r=[next(v for v in head if v["model"]==m and v["condition"]==c) for c in ("A","B")]
        y=[100*x["field_success"] for x in r]
        ax.plot([0,1],y,color=COLORS[m],marker="o",lw=2)
        for x,val in enumerate(y):ax.annotate(f"{val:.1f}%",(x,val),xytext=(0,7),textcoords="offset points",ha="center",fontsize=9)
        ax.set_xticks([0,1],["A","B"]);ax.set_xlim(-.23,1.23);ax.set_title(SHORT[m]);ax.grid(axis="y",alpha=.18)
    axes[0].set_ylabel("Clean field success (%)");axes[0].set_ylim(0,108)
    fig.suptitle("Real pilot, n = 128 paired fields per model\nFull document (A) versus tools (B)",fontsize=15)
    save(fig,"condition_slope","One observation per field and condition. The injected filing and extra repeats are excluded.")
