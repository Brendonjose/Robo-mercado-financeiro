"""Anota, sem preço, em que lista (BDI) cada papel à vista apareceu e quando; e guarda as ações das listas que ninguém lia
(fora de 02, 05 a 09, 11 e 12). O ano de 2026 também é guardado inteiro, até o último dia."""
import sys; sys.path.insert(0,'/home/user/rob-estudo')
import pathlib,time,zipfile,collections
import pandas as pd
from cerebro.coleta import cotahist as c
from comum.rede import baixar_para_arquivo
P=pathlib.Path(__file__).parents[1]; D=P/'listas'; D.mkdir(exist_ok=True); O=P/'b3_outras'; O.mkdir(exist_ok=True)
LIDAS={b'02',b'05',b'06',b'07',b'08',b'09',b'11',b'12'}
for a in [2026,2025,*range(2024,1997,-1)]:
    if (D/f'{a}.parquet').exists(): continue
    z=P/'b3zip'/f'v{a}.zip'; baixar_para_arquivo(f'{c.URL_BASE}COTAHIST_A{a}.ZIP',z,timeout=900)
    g=collections.defaultdict(lambda:['9','0',0]); fora=[]
    with zipfile.ZipFile(z) as e:
        for l in e.open(e.namelist()[0]):
            if l[24:27]!=b'010' or l[:2]!=b'01' or l[10:12]==b'12' or not c.TIPO_ACAO.match(l[39:49].decode('latin-1').strip()): continue
            k=tuple(c._campo(l,x) for x in ('ticker','isin','codbdi','especi','nome','fatcot')); d=c._campo(l,'data'); v=g[k]; v[0]=min(v[0],d); v[1]=max(v[1],d); v[2]+=1
            if l[10:12] not in LIDAS: fora.append((l[10:12].decode(),l[:10]+b'02'+l[12:]))
    pd.DataFrame([(*k,*v) for k,v in g.items()],columns='ticker isin bdi especi nome fatcot de ate n'.split()).to_parquet(D/f'{a}.parquet')
    for b in sorted({b for b,_ in fora}):
        c.ler_linhas([l for x,l in fora if x==b]).assign(bdi=b).to_parquet(O/f'{a}_{b}.parquet',index=False)
    if a==2026: c.ler_zip(z).to_parquet(P/'publico/precos/b3_bruto/2026.parquet',index=False)
    z.unlink(); print(a,len(g),sorted(collections.Counter(b for b,_ in fora).items()),flush=True); time.sleep(3)
print('FIM')
