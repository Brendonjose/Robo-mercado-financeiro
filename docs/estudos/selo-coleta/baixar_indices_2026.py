"""CDI e Ibovespa até 23/12/2026, na cópia do estudo. Mostra só datas e se bate com o que já havia."""
import sys; sys.path.insert(0,'/home/user/rob-estudo')
import pathlib,pandas as pd,numpy as np
from datetime import date
from cerebro.coleta import bcb,yahoo
P=pathlib.Path(__file__).parents[1]/'publico/macro'; D=pathlib.Path('/home/user/Rob--mercado-financeito/data/macro'); FIM=pd.Timestamp('2026-12-23')
v=pd.read_parquet(D/'cdi_diario.parquet'); n=bcb.baixar_serie(12,date(2026,11,1),FIM.date())
j=pd.concat([v,n[n.data>v.data.max()]]); j=j[j.data<=FIM]; m=v.merge(n,on='data'); print('cdi',j.data.max().date(),len(j),'repetidos iguais',(m.valor_x==m.valor_y).all(),len(m)); j.to_parquet(P/'cdi_diario.parquet',index=False)
yahoo.atualizar_ibovespa(P/'ibovespa_novo.parquet')
v=pd.read_parquet(D/'ibovespa.parquet'); n=pd.read_parquet(P/'ibovespa_novo.parquet'); m=v.merge(n,on='data'); print('ibov repetidos iguais',np.allclose(m.ibovespa_x,m.ibovespa_y,rtol=1e-6),len(m),len(v),n.data.max())
j=pd.concat([v,n[n.data>v.data.max()]]); j=j[j.data<=FIM]; j.to_parquet(P/'ibovespa.parquet',index=False); print('ibov',j.data.max().date(),len(j)); (P/'ibovespa_novo.parquet').unlink()
