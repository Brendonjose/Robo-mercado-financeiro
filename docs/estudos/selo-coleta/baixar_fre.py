import time,requests,pathlib
dest=pathlib.Path(__file__).parents[1]/'cvm'
for a in range(2010,2027):
    d=dest/f'fre_cia_aberta_{a}.zip'
    if d.exists(): continue
    r=requests.get(f'https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FRE/DADOS/{d.name}',headers={'User-Agent':'Mozilla/5.0 (compatible; robo-trader/1.0)'},timeout=600)
    print(a,r.status_code,len(r.content),flush=True); d.write_bytes(r.content); time.sleep(1)
