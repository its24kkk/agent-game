import glob,json
for f in sorted(glob.glob('live?.jsonl')):
 a=[json.loads(x) for x in open(f)][::2]
 print(f,a[0]['reflection'])
 for x in a:print(x['fact'][0],x['rep'],x['speech'],[t['tool'] for t in x['tools']],x['done'])
