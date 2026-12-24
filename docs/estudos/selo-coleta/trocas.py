import pandas as pd,pathlib
from cerebro.dados.encadeamento import encontrar_trocas
P=pathlib.Path(__file__).parents[1]; D=pathlib.Path('/home/user/Rob--mercado-financeito/data/precos')
c=['data','ticker','abertura','fechamento']
df=pd.concat([pd.read_parquet(f,columns=c) for f in (P/'acoes_antigas').glob('*.parquet') if int(f.stem)>=1998]+[pd.read_parquet(D/f'b3_bruto/{a}.parquet',columns=c) for a in (2010,2011)])
t=encontrar_trocas(df); t=t[t.data<'2011-01-01']
novo=pd.read_parquet(D/'trocas_ticker.parquet')
j=pd.concat([t[~t.antigo.isin(novo.antigo)],novo]).drop_duplicates('antigo',keep='last').sort_values('data'); j.to_parquet(P/'trocas_todas.parquet',index=False)
print(t.to_string())
