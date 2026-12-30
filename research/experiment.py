from pathlib import Path
import json, numpy as np, sklearn
from sklearn.model_selection import LeaveOneGroupOut
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix,precision_recall_fscore_support
from scipy.sparse import hstack
D=[]
for f in sorted((Path(__file__).resolve().parents[1]/'agent-game/runs').glob('*/intent_audit.jsonl')):
 for line in f.open():
  r=json.loads(line)
  if r['type']=='preview':
   p=r['proposal']
   D.append((p['original'].strip(),p['draft']['status']=='clarify',f.parent.name,r['timestamp'][:10]))
x,y,g,t=map(np.array,zip(*D))
print(sklearn.__version__,len(y),sum(y),len(set(g)),min(t),max(t),len(set(x)),sum(x==''),sum(y[x=='']))
print('mixed',[(len(s),sum(x==s),sum(y[x==s])) for s in sorted(set(x)) if len(set(y[x==s]))>1])
for purge,nonempty in [(False,False),(True,False),(True,True)]:
 if nonempty:
  k=x!=""
  x,y,g=x[k],y[k],g[k]
 P=np.zeros((6,len(y)),int)
 seen=0
 for a,b in LeaveOneGroupOut().split(x,y,g):
  seen+=np.isin(x[b],x[a]).sum()
  if purge:a=a[~np.isin(x[a],x[b])]
  v=TfidfVectorizer(analyzer='char',ngram_range=(1,3)).fit(x[a])
  def features(i):
   z=v.transform(x[i])
   l=np.log1p(np.char.str_len(x[i]))[:,None]
   q=np.hstack([l,l**2])
   return [l,z,hstack([z,l]),q,hstack([z,q])]
  for j,(u,w) in enumerate(zip(features(a),features(b)),1):
   P[j,b]=LogisticRegression(class_weight='balanced',C=1,max_iter=1000).fit(u,y[a]).predict(w)
 print('purge',purge,'seen',seen)
 for p in P:
  print(confusion_matrix(y,p).ravel(),np.round([np.mean(p==y),*precision_recall_fscore_support(y,p,average='binary',zero_division=0)[:3]],4))
 print('wins ties losses',np.unique([np.sign(sum(P[3,g==s]==y[g==s])-sum(P[2,g==s]==y[g==s])) for s in set(g)],return_counts=True))
 for a,b in [(0,5),(6,10),(11,20),(21,9999)]:
  k=(np.char.str_len(x)>=a)&(np.char.str_len(x)<=b)
  print(a,sum(k),sum(y[k]),sum((P[3]!=y)&k))
