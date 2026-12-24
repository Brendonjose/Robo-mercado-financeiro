"""Guarda as respostas cruas da B3 (dados da empresa e lista de dividendos) de cada raiz de codigo."""
import sys; sys.path.insert(0,'/home/user/rob-estudo')
import json,pathlib,pandas as pd
from cerebro.coleta import b3_dividendos as b
P=pathlib.Path(__file__).parents[1]
raizes=sorted({t[:4] for t in [*pd.read_parquet(P/'liquidos.parquet').ticker,*pd.read_parquet(P/'liquidos_antigos.parquet').ticker]})
for r in raizes:
    d=P/'b3div'/f'{r}.json'
    if d.exists(): continue
    s={}
    try:
        s['empresa']=b._pedir('GetListedSupplementCompany',{"issuingCompany":r,"language":"pt-br"},b.baixar,0.6)
        e=s['empresa'][0]
        s['dividendos']=b._linhas(e['tradingName'].strip(),b.baixar,0.6)
        print(r,e['codeCVM'],e['tradingName'],len(s['dividendos']),len(e['stockDividends']),flush=True)
    except Exception as ex:
        s['erro']=f'{type(ex).__name__}: {ex}'[:300]; print(r,'ERRO',s['erro'],flush=True)
    d.write_text(json.dumps(s))
print('FIM')
