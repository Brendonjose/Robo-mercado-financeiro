"""Depois do cofre aberto, só leitura do que já foi gravado: rendimento por ano e de onde veio o ganho. Não mede nada de novo:
repete a compra gravada, com os selos gravados, e confere que o patrimônio final é o mesmo."""
import collections,glob,pickle,sys; sys.path.insert(0,'/home/user/rob-estudo')
from datetime import date; from pathlib import Path
import numpy as np,pandas as pd
from cerebro.longo_prazo.estudo import cofre,mercado_total,rodar,simular
from cerebro.longo_prazo.selo import carregar_limites
S=Path('/tmp/claude-0/s/532146007551/scratchpad/estudo-selo')
R=pickle.loads((S/'cofre/resultado_principal.pkl').read_bytes())['principal']; s=R['_series']
print('do dia',s['selo'][0][0],'a',s['selo'][0][-1])
for n in('selo','partes_iguais','ibovespa','cdi'):
    d,r,v=s[n]; a=np.array([x.year for x in d]); print(n,{int(y):round(100*(np.prod(1+r[a==y])-1),1) for y in sorted(set(a))},{int(y):round(float(v[np.flatnonzero(a==y)[-1]])) for y in sorted(set(a))})
d,r,v=s['selo']; c=np.cumprod(1+r); f=c/np.maximum.accumulate(c)-1; k=int(f.argmin()); print('pior queda',round(float(f.min()),4),'de',d[int(c[:k+1].argmax())],'a',d[k])
p=rodar.Pastas(S,S/'publico',True,date(2026,12,23)); P=rodar.PARTES['principal']; tab=mercado_total.montar(p.saida/P.banco,P.precos_todos(p),p.ate,True)
cdi=rodar.ler_cdi(p,tab.dias); cal=simular.meses(tab,max(P.inicio,cofre.INICIO_DO_COFRE),p.ate); L=len(tab.dias)-1
nm={x:t for t,x in tab.ativos.items()}; linha={m.mes:m.compra for m in cal}; ac=np.cumsum(tab.pago,axis=0)
for arq in sorted(glob.glob(str(S/'cofre/selos_principal_*.pkl'))):
    r=simular.simular(tab,cdi,cal,simular.Robo(tab,pickle.loads(Path(arq).read_bytes()),carregar_limites()))
    igual=abs(r.valor[-1]-R['selo']['final'])<1e-6; print(Path(arq).name,'igual ao gravado:',igual)
    if not igual: continue
    g=collections.Counter(); q=collections.Counter()
    for x in r.compras:
        j,l=x['coluna'],linha[x['mes']]; u=x['valor']/(1+simular.CUSTO)/tab.medio[l,j]; g[nm[j]]+=u*(tab.preco[L,j]+ac[L,j]-ac[l,j])-x['valor']; q[nm[j]]+=x['valor']
    g=pd.Series(g).sort_values(ascending=False); print('ganho da carteira',round(R['selo']['final']-24000),'soma por papel',round(g.sum()),'maiores',g.head(5).round().to_dict(),'piores',g.tail(5).round().to_dict(),'papéis',len(g),'no positivo',int((g>0).sum()),'três maiores / total',round(g.head(3).sum()/g.sum(),3))
    break
x=pd.read_parquet(S/'cofre/painel_fiis.parquet'); print(x.columns.tolist())
