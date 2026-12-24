"""Baixa os comunicados citados e mostra só as frases sobre proporção e datas do evento, nunca com valor em reais."""
import csv,io,re,subprocess,sys,time,zipfile
S='/tmp/claude-0/s/532146007551/scratchpad/estudo-selo/'
quer=[tuple(x.split('|')) for x in sys.argv[1:]]   # pedaço do nome|de|até|palavra
for nome,de,ate,pal in quer:
    n=0
    for a in range(int(de[:4]),int(ate[:4])+1):
        z=zipfile.ZipFile(S+f'ipe/{a}.zip')
        for q in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]),'latin-1'),delimiter=';',quoting=csv.QUOTE_NONE):
            t=(q['Assunto']+' '+q['Especie']).lower()
            if nome in q['Nome_Companhia'].upper() and de<=q['Data_Entrega'][:10]<=ate and re.search(pal,t) and n<4:
                n+=1; f=S+'ipe/docs/'+q['Protocolo_Entrega']+'.pdf'
                subprocess.run(['curl','-sSL','--fail','--max-time','60','-o',f,q['Link_Download']]); time.sleep(2)
                x=subprocess.run(['pdftotext','-layout',f,'-'],capture_output=True,text=True).stdout
                x=re.sub(r'\s+',' ',x)
                fr=[s for s in re.split(r'(?<=[.;:])\s',x) if re.search(r'propor|raz[aã]o de|ex-|a partir d|passar|data-base|data de corte',s,re.I) and re.search('grup|desdobr|bonific|fraç',s,re.I) and 'R$' not in s]
                print('##',nome,q['Data_Entrega'],q['Assunto'][:70],'| texto',len(x)); [print('   -',s[:330]) for s in fr[:4]]
