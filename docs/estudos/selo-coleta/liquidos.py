import pandas as pd
D='/home/user/Rob--mercado-financeito/data/precos/b3_bruto/'
df=pd.concat([pd.read_parquet(f'{D}{a}.parquet') for a in range(2010,2027)],ignore_index=True)
pv=df.pivot_table(index='data',columns='ticker',values='volume',aggfunc='sum').fillna(0)
m=pv.rolling(60).mean()
dias=pv.index
liq={}
for a in range(2010,2027):
    for me in range(1,13):
        d=pd.Timestamp(a,me,20); d=dias[dias>=d]
        if len(d)==0: continue
        d=d[0]
        if d<dias[60]: continue
        s=m.loc[d]; s=s[s>=1e6].index
        for t in s: liq.setdefault(t,[]).append(d)
import collections
porano=collections.Counter(); 
for t,l in liq.items():
    for x in l: porano[x.year]+=1
print({a:round(n/12) for a,n in porano.items()}, len(liq), len({t[:4] for t in liq}))
nomes=df.drop_duplicates('ticker',keep='last').set_index('ticker')
out=pd.DataFrame([(t,nomes.nome[t],nomes['isin'][t],min(l),max(l),len(l),nomes['data'][t]) for t,l in liq.items()],columns='ticker nome isin prim ult n ultpreco'.split())
out.to_parquet('liquidos.parquet'); print(out.sort_values('ticker').to_string())
