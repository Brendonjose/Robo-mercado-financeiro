# Arquivos de terceiros servidos pelo site

Nada é baixado de fora: o navegador só fala com o próprio servidor. A versão está no nome do
arquivo, então trocar de versão é trocar o nome (o navegador guarda estes arquivos por um ano).

| Arquivo | O que é | Licença |
| --- | --- | --- |
| `figtree-5.3.1-latin.woff2` | Fonte Figtree, pesos 300 a 900, letras latinas com acentos. Vem do pacote npm `@fontsource-variable/figtree` 5.3.1, sem alteração | SIL OFL 1.1 (`figtree-LICENSE.txt`) |
| `echarts-5.6.0-recorte.min.js` | Apache ECharts 5.6.0 só com linha, barras, grade, dica ao tocar e desenho em SVG (inclui o zrender) | Apache 2.0 (`echarts-LICENSE.txt`, `echarts-NOTICE.txt`) e BSD 3 (`zrender-LICENSE.txt`) |

## Refazer o recorte do ECharts

Numa pasta fora do projeto: `npm init -y && npm i echarts@5.6.0 esbuild`, criar `entrada.js`:

```js
import * as echarts from 'echarts/core';
import { LineChart, BarChart } from 'echarts/charts';
import { GridComponent, TooltipComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';
echarts.use([LineChart, BarChart, GridComponent, TooltipComponent, SVGRenderer]);
export const { init, getInstanceByDom, version } = echarts;
```

e rodar `npx esbuild entrada.js --bundle --minify --format=iife --global-name=echarts --target=es2019 --legal-comments=none --define:process.env.NODE_ENV='"production"' --outfile=echarts.js`.
