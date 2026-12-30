"""Run from research/five with original local game logs. No raw text exported."""
from pathlib import Path
import csv,json,sys,collections
import numpy as np
from scipy.sparse import hstack
from sklearn.metrics import f1_score,average_precision_score,precision_recall_curve,auc
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
D=[]
for j,f in enumerate(sorted(Path('../../agent-game/runs').glob('*/intent_audit.jsonl'))):
 for line in f.read_text().splitlines():
  r=json.loads(line)
  if r['type']=='preview':
   p=r['proposal']; D.append((p['original'].strip(),int(p['draft']['status']=='clarify'),j))
x,y,g=map(np.array,zip(*D))
G=np.unique(g);L=np.array(list(map(len,x)));z=np.log1p(L)[:,None];Q=np.hstack([z,z*z])
assert (len(x),sum(y),len(G))==(218,47,11)
def f(y,p):
 return 2*(y*p).sum()/max(1,y.sum()+p.sum())
def fit(a,b):
 v=TfidfVectorizer(analyzer='char',ngram_range=(1,3)).fit(x[a])
 u,w=v.transform(x[a]),v.transform(x[b])
 sc=StandardScaler().fit(Q[a]);s,t=sc.transform(Q[a]),sc.transform(Q[b])
 opts=[(z[a],z[b]),(u,w),(hstack([u,z[a]]),hstack([w,z[b]])),(Q[a],Q[b]),(hstack([u,Q[a]]),hstack([w,Q[b]])),(s,t),(hstack([u,s]),hstack([w,t]))]
 test=[];train=[];coef=[]
 for i,(aa,bb) in enumerate(opts):
  m=LogisticRegression(C=1,class_weight='balanced',max_iter=1000).fit(aa,y[a])
  train.append(m.predict(aa));test.append(m.predict_proba(bb)[:,1])
  if i==3:coef=m.coef_[0]
 return np.array(test),np.array(train),coef
def ids(groups):return np.where(np.isin(g,groups))[0]
names=['z','text','text+z','q','text+q','sq','text+sq','nested','rule']
pred=np.zeros((len(names),len(y)));train=np.zeros((7,3));rng=np.random.default_rng(117)
curve={k:np.zeros((20,len(y)),int) for k in (2,4,6,8,10)}
tuned=np.zeros((2,len(y)))
for j in G:
 groups=G[G!=j];a,b=ids(groups),ids([j])
 te,tr,co=fit(a,b);pred[:7,b]=te
 train+=np.array([(tr*y[a]).sum(1),tr.sum(1),np.repeat(y[a].sum(),7)]).T
 inner=np.zeros_like(pred[:7])
 for h in groups:inner[:,g==h]=fit(a[g[a]!=h],ids([h]))[0]
 pick=np.argmax([f(y[a],r[a]>.5) for r in inner]);pred[7,b]=te[pick]
 for idx,m in enumerate([pick,4]):
  th=max(range(5,96,5),key=lambda t:(f(y[a],inner[m,a]>t/100),-abs(t-50)))/100
  tuned[idx,b]=te[m]>th
  print("threshold",j,idx,th)
 cuts=np.unique(np.r_[0,L[a],L[a]+1])
 score,lo,hi=max((f(y[a],(L[a]<i)|(L[a]>k)),int(i),int(k)) for i in cuts for k in cuts if i<=k)
 pred[8,b]=(L[b]<lo)|(L[b]>hi)
 print('fold',j,len(b),sum(y[b]),names[pick],lo,hi,co.round(4),flush=True)
 for rep in range(20):
  perm=rng.permutation(groups)
  for k in curve:
   aa=ids(perm[:k])
   if len(set(y[aa]))<2:curve[k][rep,b]=y[aa][0]
   else:curve[k][rep,b]=LogisticRegression(C=1,class_weight='balanced',max_iter=1000).fit(Q[aa],y[aa]).predict(Q[b])
for k,p in curve.items():print('curve',k,np.mean([f(y,r) for r in p]))
def pr(a,r):
 prec,rec,_=precision_recall_curve(y[a],r[a]);return auc(rec,prec)
def metrics(a,r):return f(y[a],r[a]>.5),pr(a,r),average_precision_score(y[a],r[a])
boot=np.random.default_rng(212).choice(G,(5000,len(G)))
B=np.array([[np.sum(row==i) for i in G] for row in boot])[:,np.searchsorted(G,g)]
B=B[(B@y)>0]
def estimates(r):
 pp=r>.5;ix=np.argsort(-r);ends=np.r_[np.where(np.diff(r[ix])!=0)[0],len(y)-1]
 w=B[:,ix];tp=(w*y[ix]).cumsum(1)[:,ends];den=w.cumsum(1)[:,ends]
 pre=np.divide(tp,den,out=np.ones_like(tp,float),where=den!=0)
 rec=tp/tp[:,[-1]]
 return np.array([2*(B@(pp*y))/(B@(y+pp)),(np.diff(rec,axis=1,prepend=0)*(pre+np.c_[np.ones(len(B)),pre[:,:-1]])/2).sum(1)])
print('valid B',len(B))
for i,r in enumerate(pred):
 res=estimates(r);print(names[i],np.round(metrics(np.arange(len(y)),r),4),'CI',np.quantile(res,[.025,.975],axis=1).round(3).flatten(),'train',round(2*train[i,0]/sum(train[i,1:]),4) if i<7 else '-')
print('diff Q-rule',np.quantile((estimates(pred[3])-estimates(pred[8]))[0],[.025,.975]))
print('nested-rule',np.quantile((estimates(pred[7])-estimates(pred[8]))[0],[.025,.975]))

for r in tuned:
 print('tune',f(y,r),np.quantile(estimates(r)[0],[.025,.975]),np.sum(y*r),sum(r))
for j in G:
 b=ids([j])
 print('pergame',j,len(b),sum(y[b]),int(sum(pred[7,b]>.5)),f(y[b],pred[7,b]>.5),f(y[b],tuned[0,b]),sum(tuned[0,b]),sum(tuned[0,b]*y[b]))
