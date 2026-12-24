"""Período aberto: ganho por papel, sem os três melhores (exploratório), faltas por ano e papéis trocados de lugar."""
import sys,pickle,collections; sys.path.insert(0,'/home/user/rob-estudo')
from pathlib import Path; from datetime import date
import numpy as np,pandas as pd
from cerebro.longo_prazo.estudo import rodar,simular,mercado_total,momento
from cerebro.longo_prazo.selo import carregar_limites
S=Path('/tmp/claude-0/s/532146007551/scratchpad/estudo-selo'); p=rodar.Pastas(S,S/'publico',False,date(2022,12,31)); P=rodar.PARTES['principal']
tab=mercado_total.montar(p.saida/P.banco,P.precos_todos(p),p.ate); cdi=rodar.ler_cdi(p,tab.dias); cal=simular.meses(tab,P.inicio,p.ate); lim=carregar_limites()
selos=rodar.calcular_selos(p,P,tab,cal); r=simular.simular(tab,cdi,cal,simular.Robo(tab,selos,lim)); print('selo',rodar.resumo(r))
nm={v:k for k,v in tab.ativos.items()}; linha={m.mes:m.compra for m in cal}; ac=np.cumsum(tab.pago,axis=0); L=len(tab.dias)-1; g=collections.Counter()
for c in r.compras:
    j,l=c['coluna'],linha[c['mes']]; u=c['valor']/1.0013/tab.medio[l,j]; g[nm[j]]+=u*(tab.preco[L,j]+ac[L,j]-ac[l,j])-c['valor']
g=pd.Series(g).sort_values(ascending=False); print('maiores',g.head(5).round(0).to_dict(),'3 maiores / total',g.head(3).sum()/g.sum())
q=[[x for x in l if x['ativo'] not in g.index[:3]] for l in selos]; print('sem os três',rodar.resumo(simular.simular(tab,cdi,cal,simular.Robo(tab,q,lim))))
velho=pickle.loads((S/'antes-da-emenda/selos_principal.pkl').read_bytes()); ap=lambda l:{x['cnpj'] for x in l if x['nivel']=='aprovada' and x['liquido']}
print('aprovações antes',sum(len(ap(l)) for l in velho),'depois',sum(len(ap(l)) for l in selos)); d=collections.Counter()
for a,b in zip(velho,selos):
    nome={x['cnpj']:x['ticker'] for x in [*a,*b]}
    d.update('-'+nome[c] for c in ap(a)-ap(b)); d.update('+'+nome[c] for c in ap(b)-ap(a))
print('meses a mais e a menos',d.most_common(40))
h=momento.Historico(p.saida/P.banco,P.precos_do_robo(p),p.ate)
for a in range(2010,2023):
    linha=[]
    for m in (4,10):
        if (a,m)<(2010,10): linha.append(None); continue
        s=[x for x in h.selos_em(date(a,m,19)) if x['liquido']]; linha.append((len(s),sum(not x['cnpj'] for x in s),sum(x['ativo'] not in h.com_fonte for x in s),sum(x['indicadores']['data_balanco'] is None for x in s),sum(x['indicadores']['lucro_12m'] is None for x in s)))
    print(a,'abril',linha[0],'outubro',linha[1],'(negociados, sem CVM, sem dividendos, sem balanço, sem lucro de 12 meses)')
