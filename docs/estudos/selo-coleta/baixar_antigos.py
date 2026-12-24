"""COTAHIST de 1995 a 2009, só ações, para a parte exploratória."""
import sys; sys.path.insert(0,'/home/user/rob-estudo')
import pathlib,time
from cerebro.coleta import cotahist
from comum.rede import baixar_para_arquivo
P=pathlib.Path(__file__).parents[1]
(P/'acoes_antigas').mkdir(exist_ok=True)
for a in range(2009,1994,-1):
    if (P/'acoes_antigas'/f'{a}.parquet').exists(): continue
    z=P/'b3zip'/f'a{a}.zip'
    baixar_para_arquivo(f'{cotahist.URL_BASE}COTAHIST_A{a}.ZIP',z,timeout=900)
    df=cotahist.ler_zip(z); df.to_parquet(P/'acoes_antigas'/f'{a}.parquet',index=False); z.unlink()
    print(a,len(df),df.ticker.nunique(),sorted(df.ticker.unique())[:4],flush=True); time.sleep(2)
print('FIM')
