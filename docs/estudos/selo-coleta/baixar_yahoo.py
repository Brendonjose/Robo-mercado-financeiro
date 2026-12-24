"""Só dividendos e desdobramentos do Yahoo (nenhum preço é guardado)."""
import json,pathlib,time,sys,logging
import pandas as pd, yfinance as yf
logging.getLogger('yfinance').setLevel(logging.CRITICAL)
P=pathlib.Path(__file__).parents[1]
lista=sys.argv[1]
ts=sorted(pd.read_parquet(P/lista).ticker)
tro=pd.read_parquet('/home/user/Rob--mercado-financeito/data/precos/trocas_ticker.parquet')
novo=dict(zip(tro.antigo,tro.novo))
def fim(t):
    while t in novo: t=novo[t]
    return t
for t in sorted({fim(t) for t in ts}|set(ts)):
    d=P/'yahoo'/f'{t}.json'
    if d.exists(): continue
    for n in range(3):
        try:
            h=yf.Ticker(f'{t}.SA').history(start='2004-01-01',auto_adjust=False,actions=True)
            f=lambda c:[(x.strftime('%Y-%m-%d'),float(v)) for x,v in h[c].items() if v>0] if len(h) and c in h else []
            r={'n':len(h),'dividendos':f('Dividends'),'desdobramentos':f('Stock Splits'),'primeiro':str(h.index[0])[:10] if len(h) else None,'ultimo':str(h.index[-1])[:10] if len(h) else None}
            d.write_text(json.dumps(r)); print(t,r['n'],len(r['dividendos']),len(r['desdobramentos']),flush=True); break
        except Exception as e: print(t,'ERRO',e,flush=True); time.sleep(10*(n+1))
    time.sleep(1)
print('FIM')
