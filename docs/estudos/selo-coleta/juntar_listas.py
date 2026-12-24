"""b3_especial passa a ter também as ações das listas que ninguém lia (BDI 58 e outras; menos a 10, de direitos e recibos)."""
import pandas as pd; from pathlib import Path
P=Path(__file__).parents[1]
for f in sorted((P/'b3_especial_antes').glob('*.parquet')):
    e=pd.read_parquet(f); n=[pd.read_parquet(x).drop(columns='bdi') for x in sorted((P/'b3_outras').glob(f'{f.stem}_*.parquet')) if not x.stem.endswith('_10')]
    j=pd.concat([e,*n]).drop_duplicates(['data','ticker'],keep='first').sort_values(['data','ticker']).reset_index(drop=True); j.to_parquet(P/'b3_especial'/f.name,index=False)
    if len(j)>len(e): print(f.stem,'a mais:',{b.stem[5:]:sorted(set(pd.read_parquet(b,columns=['ticker']).ticker))[:25] for b in (P/'b3_outras').glob(f'{f.stem}_*.parquet') if not b.stem.endswith('_10')})
