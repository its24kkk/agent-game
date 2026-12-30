from pathlib import Path
import zipfile,re,sys
g=Path('../agent-game');f=Path('five')
name=sys.argv[1]
dirs=['agents','core','data','prompts','eval','tests','tools']
files=[(p,'agent-game/'+str(p.relative_to(g))) for d in dirs for p in (g/d).glob('*') if p.suffix in ('.py','.md','.json')]
files+=[(g/n,'agent-game/'+n) for n in ['app.py','cli.py','config.yaml','requirements.txt','pyproject.toml']]
files+=[(f/n,'research/five/'+n) for n in ['GRADED.md','version.py','steps_run.py','steps_report.py','graded_paper.md','grade_tests.txt']]
files+=[(p,'research/'+str(p)) for p in (f/'steps').iterdir() if p.suffix in ('.json','.jsonl','.csv') or p.name=='requests']
with zipfile.ZipFile(name+'.zip','w',8) as z:
 for p,n in files:
  b=p.read_bytes()
  assert not re.search(rb'sk-[a-zA-Z0-9_-]{15,}|gh[pousr]_[a-zA-Z0-9]{20,}|/Users/[^/]+/|/private/var/',b),p
  z.writestr(n,b)
print(len(files),Path(name+'.zip').stat().st_size)
