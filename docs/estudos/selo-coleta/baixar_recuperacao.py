"""Ações negociadas fora do lote padrão por recuperação judicial/extrajudicial, regime especial etc. (BDI 05 a 09 e 11)."""
import sys; sys.path.insert(0,'/home/user/rob-estudo')
import pathlib,time,zipfile
from cerebro.coleta import cotahist
from comum.rede import baixar_para_arquivo
P=pathlib.Path(__file__).parents[1]; D=P/'b3_especial'; D.mkdir(exist_ok=True); (P/'b3zip').mkdir(exist_ok=True)
for a in [*range(2010,2027),*range(2009,1997,-1)]:
    if (D/f'{a}.parquet').exists(): continue
    z=P/'b3zip'/f'r{a}.zip'; n=P/'b3zip'/f'n{a}.zip'
    baixar_para_arquivo(f'{cotahist.URL_BASE}COTAHIST_A{a}.ZIP',z,timeout=900)
    with zipfile.ZipFile(z) as e, zipfile.ZipFile(n,'w') as s:
        nome=e.namelist()[0]
        linhas=[l[:10]+b'02'+l[12:] for l in e.open(nome) if l[:2]==b'01' and l[10:12] in (b'05',b'06',b'07',b'08',b'09',b'11') and l[24:27]==b'010']
        s.writestr(nome,b''.join(linhas))
    df=cotahist.ler_zip(n); df.to_parquet(D/f'{a}.parquet',index=False); z.unlink(); n.unlink()
    print(a,len(df),df.ticker.nunique(),sorted(df.ticker.unique())[:60],flush=True); time.sleep(2)
print('FIM')
