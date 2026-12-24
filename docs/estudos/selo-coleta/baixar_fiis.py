"""Preços anuais dos FIIs (COTAHIST), um arquivo por vez; o zip é apagado depois de lido."""
import sys; sys.path.insert(0,'/home/user/rob-estudo')
import pathlib,time
from cerebro.coleta import cotahist
from comum.rede import baixar_para_arquivo
P=pathlib.Path(__file__).parents[1]
(P/'fii_bruto').mkdir(exist_ok=True)
for a in range(2015,2027):
    if (P/'fii_bruto'/f'{a}.parquet').exists(): continue
    z=P/'b3zip'/f'{a}.zip'
    baixar_para_arquivo(f'{cotahist.URL_BASE}COTAHIST_A{a}.ZIP',z,timeout=900)
    df=cotahist.ler_zip(z,fiis=True); df.to_parquet(P/'fii_bruto'/f'{a}.parquet',index=False); z.unlink()
    print(a,len(df),df.ticker.nunique(),flush=True); time.sleep(2)
print('FIM')
