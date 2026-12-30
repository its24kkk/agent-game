from stats import *
for suffix in ['00','01','10','11']:
 group=[r for r in rows if r[0].endswith(suffix) and 'quiet' not in r[0]]
 print(suffix, [sum(x[i] for x in group) for i in [4,5,6,7,13,14,15,16,17,18]],'recall',sum(bool(re.search('白鹭|白鷺|蓝色|藍色|刑警',t or '')) for k,i,t in q if k.endswith(suffix)))
for d in data:
 if d['tag'].startswith('quiet'):
  print(d['tag'],[t[:2]+[t[4]] for t in d['turns'] if t[1]=='counter'],[(v['title'],v['accepted']) for v in d['verdicts']])
