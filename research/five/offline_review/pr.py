import numpy as np
from sklearn.metrics import *
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
s=np.loadtxt('scores.txt',skiprows=1)
assert len(s)==72
y=np.tile([1,1,1,0,0,0],12)
t=max(set(s[:24]),key=lambda v:(f1_score(y[:24],s[:24]>=v),v))
y,s=y[24:],s[24:]
p,r,z=precision_recall_curve(y,s)
print(t,confusion_matrix(y,s>=t),average_precision_score(y,s),auc(r,p),f1_score(y,s>=t),(s>=t).reshape(-1,6).sum(0))
fig,ax=plt.subplots(figsize=(6,3.5))
ax.step(r,p,where='post',color='#17666b',lw=2,label='Sentence similarity')
ax.axhline(.5,color='#8b9199',ls='--',label='Prevalence')
ax.scatter(recall_score(y,s>=t),precision_score(y,s>=t),color='#ba431f',label='Development threshold',zorder=5)
ax.set(xlabel='Recall',ylabel='Precision',xlim=(-.02,1.02),ylim=(-.02,1.04))
ax.legend(frameon=False);fig.tight_layout();fig.savefig('pr.png',dpi=180)
