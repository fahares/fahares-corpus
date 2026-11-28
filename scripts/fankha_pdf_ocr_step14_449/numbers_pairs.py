"""Numbers of the Fankha text that the PDF's text layer has otherwise on the same page (fahares step 14.452).
Copy numbers at the head of an item («934.») are left out: the PDF's own list numbering scrambles them. A text number
and a PDF number pair when they differ by one digit (or two swapped, or one more or less) and share a neighbour word."""
import sys,json,re,subprocess,collections
sys.path.insert(0,'.'); from rec import page_lines
TR=str.maketrans({**{chr(0x6F0+k):str(k) for k in range(10)},**{chr(0x660+k):str(k) for k in range(10)},'ي':'ی','ك':'ک','ى':'ی'})
vol=int(sys.argv[1])
t=subprocess.run(['git','-C','/home/tabib/projects/apps/fahares-corpus','show',f'e71cd0b^:text/fankha/fankha_vol_{vol:02d}.txt'],capture_output=True,text=True).stdout
marks=[(m.start(),m.end(),int(m.group(1))) for m in re.finditer(r'<!-- page: (\d+) -->',t)]
spans=collections.defaultdict(list)
for k,(s,e,pg) in enumerate(marks): spans[pg].append((e,marks[k+1][0] if k+1<len(marks) else len(t)))
TOK=re.compile(r'\d+|[^\W\d_]+')
def numtoks(s,base=0,skip_item=True):
    out=[]; toks=[(m.group(),m.start()+base,m.end()+base) for m in TOK.finditer(s)]
    for i,(w,a,b) in enumerate(toks):
        if not w.isdigit(): continue
        if skip_item:
            ls=s.rfind('\n',0,a-base)+1
            if not s[ls:a-base].strip() and s[b-base:b-base+1]=='.': continue   # an item's own number
        L=toks[i-1][0] if i>0 else ''; R=toks[i+1][0] if i+1<len(toks) else ''
        out.append((w,a,b,(L,R)))
    return out
def close(x,y):
    if x==y: return False
    if len(x)==len(y):
        d=[i for i in range(len(x)) if x[i]!=y[i]]
        return len(d)==1 or (len(d)==2 and d[1]==d[0]+1 and x[d[0]]==y[d[1]] and x[d[1]]==y[d[0]])
    if abs(len(x)-len(y))==1:
        a,b=(x,y) if len(x)>len(y) else (y,x)
        return any(a[:i]+a[i+1:]==b for i in range(len(a)))
    return False
res=[]
for p in json.load(open(f'pairs/full_{vol:02d}.json'))['pages']:
    pg=p['page']
    T=[]
    for (s,e) in spans[pg]: T+=numtoks(t[s:e],s)
    P=[]
    for l in page_lines(p['pdf']):
        l=l.translate(TR); P+=[(w,nb) for (w,a,b,nb) in numtoks(l,0,skip_item=True) if not re.match(r'^\s*\d+\s*\.',l) or l.strip().find(w)>3]
    pc=collections.Counter(w for w,_ in P); pc.update(w[::-1] for w,_ in P if w[::-1]!=w)
    tc=collections.Counter(w for w,*_ in T)
    for w,a,b,nb in T:
        if pc[w]>=tc[w] or len(w)<2: continue
        def fits(pnb):
            # the PDF may give a run of numbers in the other order («5 / 17» for «17/5»): a side matches either side
            hits=sum(1 for x in nb if x and x in pnb)
            return hits>=2 if len(w)<=2 else hits>=1
        cands=[(pw,pnb) for pw,pnb in P if len(pw)>=2 and close(w,pw) and pc[pw]>tc.get(pw,0) and fits(pnb) and tc.get(pw,0)==0]
        cands=list({c[0]:c for c in cands}.values())
        if len(cands)==1:
            res.append(dict(vol=vol,page=pg,pdf=p['pdf'],text=w,print=cands[0][0],pos=[a,b],ctx=t[max(0,a-50):b+40]))
json.dump(res,open(f'nums/nums_{vol:02d}.json','w'),ensure_ascii=False)
print(vol,len(res),flush=True)
