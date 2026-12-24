import sys,time,requests,pathlib
B='https://dados.cvm.gov.br/dados/'
dest=pathlib.Path('/tmp/claude-0/s/532146007551/scratchpad/estudo-selo/cvm')
urls=[]
for a in range(2010,2027):
    urls.append(B+f'CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_{a}.zip')
    urls.append(B+f'CIA_ABERTA/DOC/ITR/DADOS/itr_cia_aberta_{a}.zip')
    urls.append(B+f'CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{a}.zip')
    if a>=2016: urls.append(B+f'FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_{a}.zip')
urls.append(B+'CIA_ABERTA/CAD/DADOS/cad_cia_aberta.csv')
for u in urls:
    d=dest/u.rsplit('/',1)[1]
    if d.exists(): continue
    try:
        r=requests.get(u,headers={'User-Agent':'Mozilla/5.0 (compatible; robo-trader/1.0)'},timeout=300)
        print(r.status_code,len(r.content),u,r.headers.get('Last-Modified'),flush=True)
        if r.status_code==200: d.write_bytes(r.content)
    except Exception as e: print('ERRO',u,e,flush=True)
    time.sleep(1)
print('FIM')
