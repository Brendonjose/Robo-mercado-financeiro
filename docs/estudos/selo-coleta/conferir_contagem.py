"""Todo salto sem evento: número de ações na CVM antes e depois, sem os eventos anotados no meio, e os comunicados da época.
Mostra papel, dia e fator. Nenhum preço."""
import collections,csv,glob,io,math,sqlite3,sys,zipfile
import pandas as pd
S='/tmp/claude-0/s/532146007551/scratchpad/estudo-selo/'
so=lambda x:''.join(k for k in str(x) if k.isdigit()).zfill(14)
def le(z,n): return csv.DictReader(io.TextIOWrapper(z.open(n),'latin-1'),delimiter=';',quoting=csv.QUOTE_NONE)
c=sqlite3.connect(f'file:{S}cofre/base.db?mode=ro',uri=True)
cn=collections.defaultdict(set)
for a,b in c.execute("select a.ativo,k.cnpj from ativos a join codigos k using(ticker) where k.cnpj is not null"): cn[a].add(so(b))
ev=collections.defaultdict(set)
for t in('desdobramentos',):
    for a,d,f in c.execute(f"select ativo,data,fator from {t}"): ev[a].add((d,f))
h=collections.defaultdict(dict)
for f in sorted(glob.glob(S+'cvm/itr_cia_aberta_202[2-6].zip')+glob.glob(S+'cvm/dfp_cia_aberta_202[2-6].zip')):
    z=zipfile.ZipFile(f)
    for n in z.namelist():
        if 'composicao_capital' in n:
            for q in le(z,n):
                v=float(q.get('QT_ACAO_TOTAL_CAP_INTEGR') or 0)
                if v: h[so(q['CNPJ_CIA'])][q['DT_REFER']]=v
ipe=collections.defaultdict(list)
for a in range(2023,2027):
    z=zipfile.ZipFile(S+f'ipe/{a}.zip')
    for q in le(z,z.namelist()[0]):
        t=(q['Tipo']+' '+q['Especie']+' '+q['Assunto']).lower()
        k=[w for w in('grupamento','desdobramento','bonifica','aumento de capital','cisão','incorpora','redução de capital','resgate de a') if w in t]
        if k: ipe[so(q['CNPJ_Companhia'])].append((q['Data_Entrega'],q['Assunto'][:90] or q['Especie']))
L=[l.split() for l in open(S+'saltos_cofre.txt').read().splitlines()[1:]]
L=[p for p in L if len(p)==3 and p[1]!='2026-10-26']
resto=[];ok=0
for a,d,_ in L:
    s={}
    for k in cn.get(a,()): s|=h.get(k,{})
    an=[k for k in s if k<d]; de=[k for k in s if k>=d]
    if an and de:
        i,j=max(an),min(de); r=s[j]/s[i]
        for x,f in ev[a]:
            if i<x<=j: r/=f
        r=min((r,r*1000,r/1000),key=lambda v:abs(math.log(v)))
        if abs(math.log(r))<=.05: ok+=1; continue
        resto.append((a,d,i,j,round(r,4)))
    else: resto.append((a,d,max(an,default='-'),min(de,default='-'),None))
print(len(L),'saltos;',ok,'com a mesma contagem de ações')
comum=[r for r in resto if r[4]]; sem=[r for r in resto if not r[4]]
print('CONTAGEM MUDOU',len(comum)); [print(*r) for r in comum]
print('SEM CONTAGEM DE UM LADO',len(sem)); 
for r in sem: print(*r[:4])
if '-i' in sys.argv:
    print('COMUNICADOS de grupamento/desdobramento/bonificação, de 90 dias antes a 15 depois')
    from datetime import date,timedelta
    vistos=set()
    for a,d,*_ in resto:
        D=date.fromisoformat(d)
        for k in cn.get(a,()):
            for e,t in sorted(ipe[k]):
                if D-timedelta(90)<=date.fromisoformat(e[:10])<=D+timedelta(15) and any(w in t.lower() for w in('grupamento','desdobr','bonifica')) and (a,e,t) not in vistos:
                    vistos.add((a,e,t)); print(a,'|',d,'|',e,t)
