import pandas as pd,pathlib
P=pathlib.Path(__file__).parents[1]
df=pd.concat([pd.read_parquet(f) for f in sorted((P/'acoes_antigas').glob('*.parquet'))],ignore_index=True)
pv=df.pivot_table(index='data',columns='ticker',values='volume',aggfunc='sum').fillna(0); m=pv.rolling(60).mean()
print({a:int((m[m.index.year==a]>=1e6).sum(axis=1).median()) for a in range(1996,2010)})
ok=m[m.index>='2000-10-01']; t=sorted(ok.columns[(ok>=1e6).any()])
ja=set(pd.read_parquet(P/'liquidos.parquet').ticker); print(len(t),len(set(t)-ja),sorted(set(t)-ja))
pd.DataFrame({'ticker':t}).to_parquet(P/'liquidos_antigos.parquet')
from cerebro.dados import encadeamento
