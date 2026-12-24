import sys; sys.path.insert(0,'/home/user/rob-estudo')
import pathlib,yfinance as yf,pandas as pd
from datetime import date
from cerebro.coleta import bcb
P=pathlib.Path(__file__).parents[1]
a=bcb.baixar_serie(12,date(1995,1,2),date(2009,12,31)); print(len(a)); a.to_parquet(P/'cdi_antigo.parquet')
h=yf.Ticker('^BVSP').history(start='1995-01-01',end='2010-01-10',auto_adjust=False); h=h.reset_index(); d=pd.DataFrame({'data':pd.to_datetime(h.Date).dt.tz_localize(None).dt.normalize(),'ibovespa':h.Close}); print(len(d),d.head(2)); d.to_parquet(P/'ibov_antigo.parquet')
