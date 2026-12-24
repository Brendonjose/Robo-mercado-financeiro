"""Lista de dividendos da B3 por nome de pregão, para todos os nomes que os papéis líquidos já tiveram."""
import sys; sys.path.insert(0,'/home/user/rob-estudo')
import json,pathlib,re,pandas as pd
from cerebro.coleta import b3_dividendos as b
P=pathlib.Path(__file__).parents[1]
D='/home/user/Rob--mercado-financeito/data/precos/b3_bruto/'
liq=set(pd.read_parquet(P/'liquidos.parquet').ticker)|set(pd.read_parquet(P/'liquidos_antigos.parquet').ticker)
tro=pd.read_parquet(P/'trocas_todas.parquet')
for _ in range(3):
    liq|=set(tro.novo[tro.antigo.isin(liq)])|set(tro.antigo[tro.novo.isin(liq)])
df=pd.concat([pd.read_parquet(f'{D}{a}.parquet',columns=['ticker','nome','data']) for a in range(2010,2027)]+[pd.read_parquet(f,columns=['ticker','nome','data']) for f in (P/'acoes_antigas').glob('*.parquet') if int(f.stem)>=1998])
df=df[df.ticker.isin(liq)]
n=df.groupby(['ticker','nome'],as_index=False).data.agg(['min','max']); n.to_parquet(P/'nomes.parquet')
print(len(n),n.nome.nunique(),flush=True)
for nome in sorted(n.nome.unique()):
    d=P/'b3nome'/(re.sub(r'\W','_',nome)+'.json')
    if d.exists(): continue
    try: r={'nome':nome,'dividendos':b._linhas(nome,b.baixar,0.6)}; print(nome,len(r['dividendos']),flush=True)
    except Exception as ex: r={'nome':nome,'erro':str(ex)[:200]}; print(nome,'ERRO',r['erro'],flush=True)
    d.write_text(json.dumps(r))
print('FIM')
