"""Puts the printed numbers into the Fankha text (fahares step 14.452): the automatic shelfmarks and citations, and
the judged PRINT rows. Each number is found by its context in the old text (the word fixes moved positions) inside
its page, and replaced only where that context occurs once."""
import json,csv,re,subprocess,collections,sys
C='/home/tabib/projects/apps/fahares-corpus/.claude/worktrees/fankha-pdf-ocr/text/fankha'
A=json.load(open('nums/auto.json')); J={x['id']:x for x in json.load(open('nums/judge_items.json'))}
V={}
for n in ('00','01','02'):
    for r in csv.DictReader(open(f'nums/verdict_{n}.tsv'),delimiter='\t'): V[r['id']]=r['verdict']
fix=A+[J[i] for i,v in V.items() if v=='PRINT']
old={}
st=collections.Counter(); applied=[]
byvol=collections.defaultdict(list)
for x in fix: byvol[x['vol']].append(x)
for v,L in sorted(byvol.items()):
    o=subprocess.run(['git','-C','/home/tabib/projects/apps/fahares-corpus','show',f'e71cd0b^:text/fankha/fankha_vol_{v:02d}.txt'],capture_output=True,text=True).stdout
    p=f'{C}/fankha_vol_{v:02d}.txt'; t=open(p).read()
    for x in sorted(L,key=lambda x:-x['pos'][0]):
        a,b=x['pos']
        a0=t.find(f"<!-- page: {x['page']} -->"); b0=t.find('<!-- page:',a0+5); b0=b0 if b0>0 else len(t)
        done=False
        for k in (20,12,8,5):
            left=o[max(0,a-k):a]; right=o[b:b+k]
            seg=t[a0:b0]; needle=left+x['text']+right
            if '\n' in left: left=left[left.rfind('\n'):]
            if '\n' in right: right=right[:right.find('\n')+1]
            needle=left+x['text']+right
            if seg.count(needle)==1:
                i=a0+seg.index(needle)+len(left)
                t=t[:i]+x['print']+t[i+len(x['text']):]
                b0+=len(x['print'])-len(x['text'])
                st['applied']+=1; applied.append(dict(vol=v,page=x['page'],kind=x['kind'],old=x['text'],new=x['print'],context=(left+x['print']+right).strip())); done=True; break
        if not done: st['not placed']+=1
    if '--write' in sys.argv: open(p,'w').write(t)
print(dict(st),len(fix))
json.dump(applied,open('nums/applied.json','w'),ensure_ascii=False)
