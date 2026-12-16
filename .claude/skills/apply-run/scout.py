#!/usr/bin/env python3
"""List fresh, unapplied internships from every ATS board known to the board. Read-only. Run: python3 -I .claude/skills/apply-run/scout.py"""
import sqlite3,re,json,html,os,urllib.request,datetime as dt,concurrent.futures as cf
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__),'..','..','..'))
home=os.path.join(ROOT,'data')+os.sep
db=sqlite3.connect(f'file:{home}board.db?mode=ro',uri=True)
# Places to rank first come from config/board.json (primary and secondary state labels).
try: _cfg=json.load(open(os.path.join(ROOT,'config','board.json')))
except Exception: _cfg={}
NEAR=r'|'.join(re.escape(x) for x in [_cfg.get('primary_state'),_cfg.get('primary_label'),_cfg.get('secondary_state'),_cfg.get('secondary_label')] if x) or r'(?!)'
norm=lambda s:re.sub(r'[^a-z0-9]','',s.lower())

slugs=set()
for (u,) in db.execute("select url from jobs where url is not null"):
    for k,p in (('gh',r'greenhouse\.io/(?:embed/job_(?:app|board)\?for=)?([\w-]+)'),('lv',r'jobs\.lever\.co/([\w-]+)'),('ab',r'jobs\.ashbyhq\.com/([\w.%-]+)')):
        for s in re.findall(p,u):
            if s not in('embed','v1'): slugs.add((k,s.lower()))

rows=[r.split('|') for r in open(home+'applications.md').read().splitlines()]
done=[(norm(p[3]),norm(p[4])) for p in rows if len(p)>8 and p[7].strip().lower()=='applied']
done+=[(norm(c),norm(t)) for c,t in db.execute("select company,title from jobs where status='APPLIED'")]

def get(u): return json.load(urllib.request.urlopen(u,timeout=12))
def iso(s): return dt.datetime.fromisoformat(s.replace('Z','+00:00'))
def scan(a):
    k,s=a
    try:
        if k=='gh': return [(k,s,str(j['id']),j['title'],j['location']['name'],iso(j.get('first_published') or j['updated_at'])) for j in get(f'https://boards-api.greenhouse.io/v1/boards/{s}/jobs')['jobs']]
        if k=='lv': return [(k,s,j['id'],j['text'],j['categories'].get('location',''),dt.datetime.fromtimestamp(j['createdAt']/1000,dt.timezone.utc)) for j in get(f'https://api.lever.co/v0/postings/{s}?mode=json')]
        return [(k,s,j['id'],j['title'],j.get('location',''),iso(j['publishedAt'])) for j in get(f'https://api.ashbyhq.com/posting-api/job-board/{s}')['jobs']]
    except Exception: return []

WANT=r'software|data|back.?end|full.?stack|front.?end|\bAI\b|machine learning|\bML\b|developer|platform|cloud|infrastructure|SWE|automation|security|test'
SKIP=r'ph\.?d|master|mba|spring|winter|2026|co-?op|hardware|firmware|mechanical|electrical|marketing|sales|recruit|design|product manag|clearance'
ABROAD=r'india|canada|toronto|vancouver|montreal|ottawa|london|\buk\b|poland|germany|france|china|singapore|israel|brazil|mexico|japan|korea|australia|ireland|netherlands|spain|bangalore|bengaluru|hyderabad|pune|taiwan|hong kong|dublin|serbia|romania|colombia|vietnam|egypt|switzerland|warsaw'

def screen(r):
    """Add flags: ESSAY / CERTIFY / CITIZEN / BOT-QUESTION, plus grad-date text."""
    k,s,i=r['ats'],r['slug'],r['id']; flags=[]; body=''
    try:
        if k=='gh':
            j=get(f'https://boards-api.greenhouse.io/v1/boards/{s}/jobs/{i}?questions=true')
            body=re.sub('<[^>]+>',' ',html.unescape(j['content']))
            for q in j.get('questions',[]):
                lab=q['label']
                if re.search(r'\bLLM\b|AI agent',lab): flags.append('BOT-QUESTION')
                if not q.get('required'): continue
                if re.search(r'certif|attest|by typing|by signing',lab,re.I): flags.append('CERTIFY')
                elif q['fields'][0]['type']=='textarea' or re.search(r'why|describe|tell us|cover letter|transcript',lab,re.I): flags.append('ESSAY/UPLOAD')
        elif k=='lv':
            body=json.dumps(get(f'https://api.lever.co/v0/postings/{s}/{i}'))
    except Exception: flags.append('UNSCREENED')
    if k!='gh': flags.append('CHECK-FORM')
    if re.search(r'u\.?s\.? citizen|security clearance',body,re.I): flags.append('CITIZEN?')
    r['flags']=sorted(set(flags))
    r['grad']=(re.findall(r'(?:graduat\w+|class of)[^.<"]{0,45}20\d\d',body,re.I) or [''])[0]
    return r

now=dt.datetime.now(dt.timezone.utc)
with cf.ThreadPoolExecutor(24) as ex: jobs=[x for res in ex.map(scan,slugs) for x in res]
out=[]
for k,s,i,t,l,d in jobs:
    age=(now-d).total_seconds()/3600
    if age>24*30 or not re.search(r'\bintern(ship)?\b',t,re.I) or not re.search(WANT,t,re.I) or re.search(SKIP,t,re.I) or re.search(ABROAD,l or '',re.I): continue
    c=norm(s); same=[tt for cc,tt in done if cc and (cc.startswith(c[:7]) or c.startswith(cc[:7]))]
    if norm(t) in same: continue
    url={'gh':f'https://job-boards.greenhouse.io/embed/job_app?for={s}&token={i}','lv':f'https://jobs.lever.co/{s}/{i}/apply','ab':f'https://jobs.ashbyhq.com/{s}/{i}/application'}[k]
    out.append(dict(hours=round(age),ats=k,slug=s,id=i,title=t,loc=l or '',url=url,same_company=bool(same),near=bool(re.search(NEAR,l or ''))))
# today first, then nearby, then newest
out.sort(key=lambda r:(r['hours']>24,not r['near'],r['hours']))
with cf.ThreadPoolExecutor(12) as ex: out=list(ex.map(screen,out))
dest=os.path.join(ROOT,'tmp','apply-queue.json'); os.makedirs(os.path.dirname(dest),exist_ok=True)
json.dump(out,open(dest,'w'),indent=1)
print(len(slugs),'boards,',len(out),'candidates ->',dest)
for r in out[:80]:
    print(f"{r['hours']/24:4.1f}d {'NEAR ' if r['near'] else '     '} {r['slug'][:18]:18} {r['title'][:46]:46} {'SAMECO ' if r['same_company'] else ''}{','.join(r['flags'])} {r['grad'][:40]}")
