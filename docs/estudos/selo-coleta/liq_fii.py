import pandas as pd,pathlib
P=pathlib.Path(__file__).parents[1]
df=pd.concat([pd.read_parquet(f) for f in sorted((P/'fii_bruto').glob('*.parquet'))],ignore_index=True)
pv=df.pivot_table(index='data',columns='ticker',values='volume',aggfunc='sum').fillna(0); m=pv.rolling(60).mean()
print({a:int((m[m.index.year==a]>=1e6).sum(axis=1).median()) for a in range(2015,2027)})
ok=m[m.index>='2016-12-01']; t=sorted(ok.columns[(ok>=1e6).any()]); a=m[(m.index>='2016-12-01')&(m.index<'2023')]; print(len(t),'ate 2022:',int((a>=1e6).any().sum()))
pd.DataFrame({'ticker':t}).to_parquet(P/'liquidos_fii.parquet')
u=df.groupby('ticker').data.max(); print('ja saidos ate 2026-06',[(x,u[x].date().isoformat()) for x in t if u[x]<pd.Timestamp('2026-06-01')])
