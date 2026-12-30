import json,collections,pathlib
for file in ['stub.jsonl','live.jsonl']:
 if not pathlib.Path(file).exists():continue
 a=[json.loads(x) for x in open(file)]
 print(file,len(a))
 for f in ['raw','exact']:
  for p in ['stock','social']:
   b=[x for x in a if x['fact']==f and x['policy']==p]
   print(f,p,len(b),*[sum(bool(x[k]) for x in b) for k in ['api','retained','tools','world','autonomy','done']])
 for n in dict.fromkeys(x['scene'] for x in a):
  b=[x for x in a if x['scene']==n and x['policy']=='stock']
  print(n,b[0]['reflection'],max(x['tokens'] for x in b),[(sum(x['done'] for x in b if x['fact']==f),sum(x['autonomy'] for x in b if x['fact']==f)) for f in ['raw','exact']],collections.Counter(t['tool'] for x in b for t in x['tools']))
