# Coletor de diários oficiais: Macapá (AP) e Fortaleza (CE)

**Intervalo coletado:** 30/09/2026 a 28/11/2026 (60 dias; coleta em 28/11/2026, horário de Brasília).
**Resultado:** 78 edições: Macapá 39 (nº 5385–5423) e Fortaleza 39 (nº 18408–18446), todas normais; verificação com 0 erros.

## Como rodar

Requer Python 3.12+ e [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) com o idioma `por` no PATH.

```
pip install -r requirements.txt
python coletor.py --inicio 2026-09-30 --fim 2026-11-28     # ~70 min, quase tudo OCR
python verificar.py --inicio 2026-09-30 --fim 2026-11-28   # termina com código 1 se houver problema
```

## Como cada fonte funciona

**Macapá** (WordPress + Livewire, uma aba por mês). Leio o `wire:snapshot` e o token da página e repito o `POST /livewire/update` com `setMonth`. Uso `requests.Session` porque o token depende do cookie.
- A aba agrupa pela data do *post*, não da edição (a 5183-A, de novembro, aparece em dezembro). Por isso peço desde o mês anterior ao início e filtro pela data de cada diário.
- A extra tem o mesmo `id` da normal; só o `-A` no título as diferencia.
- Os nomes dos PDFs não seguem padrão, então a URL vem sempre da listagem.
- Muitos PDFs são só imagem: página com menos de 100 caracteres vai para o OCR (1.094 de 1.138 páginas). Testei de 100 a 400 dpi: o acerto estabiliza em 150 (~92%); usei 300 como margem.

**Fortaleza** (React + API JSON). `POST /api/search` por mês, paginado por `hasMoreItems`; o PDF já tem texto.
- Há reenvios do mesmo arquivo (`18438 (1).pdf`, `18434-t.pdf`), que descarto pela chave (número, tipo, tamanho).
- Existe captcha (hoje desligado). Se ligar, o coletor para: contorná-lo seria burlar uma proteção.
- Pausa de 10 s: com os 5 s sugeridos pela API houve bloqueio, e reduzir pouparia só ~7 min. Confiro o `Content-Type`, porque o bloqueio responde HTTP 200 com HTML.

**Tipos:** `-A` no título → `extra`; `s` no número ou "suplem" no nome → `suplemento`; "extra" no nome → `extra`; o resto → `normal` (o original fica em `tipo_original`).

## Como sei que não faltou nenhuma edição

1. **Numeração sequencial:** o `verificar.py` exige a sequência sem buracos e que toda extra ou suplemento tenha a normal de mesmo número.
2. **Dias úteis sem edição:** a numeração não vê as pontas do intervalo. Os avisos foram 12/10, 02/11 e 20/11 (feriados nacionais) e 30/10, nas duas fontes, com numeração contínua (5405→5406, 18428→18429), compatível com o ponto facultativo do Dia do Servidor (a confirmar). Num teste em 26/11 às 22h, a edição de Fortaleza do dia ainda não tinha saído: a numeração não percebeu, o aviso sim.
3. **Duplicatas e texto ilegível:** mesma edição, URL ou texto; poucos caracteres por página; menos de 15% de palavras comuns (lixo de OCR).
4. **Sabotagem:** linha duplicada, linha apagada e texto vazio fazem o verificador terminar com código 1.

## Saída

`dados/edicoes.jsonl`, uma edição por linha. Escolhi JSONL porque aceita acrescentar linhas sem reescrever o arquivo (coleta retomável) e não quebra com textos longos, como o CSV.

## Com mais tempo

- Pré-processar as imagens antes do OCR e conferir a contagem com o RSS de Macapá.
- Uma lista de feriados municipais, para o aviso de dia útil virar erro.
- **Escala:** a coleta é sequencial de propósito, para ser gentil com a fonte e simples. O gargalo é o OCR (~55 de 70 min); eu paralelizaria entre fontes e poria o OCR numa fila com workers.

## O que quebraria primeiro

O Livewire de Macapá: `snapshot` e `setMonth` são detalhes internos. Se mudarem, o coletor falha alto em vez de coletar errado.

## Parte mais frágil

A chave de reenvio de Fortaleza. Incluí o tamanho para não fundir documentos diferentes, mas dois com o mesmo número e tamanho ainda seriam fundidos em silêncio.

## Uso de IA

Usei o Claude Code em todo o projeto, como guia e para escrever e executar o código. Antes, a IA fez uma versão completa para validar a abordagem; depois reconstruímos tudo etapa por etapa neste repositório (um PR por etapa), para que eu analisasse cada parte.

- **O que eu fiz:** investiguei as fontes no navegador e registrei as armadilhas em `notas.md`, que guiaram o código; revisei cada etapa antes do merge.
- **Decisões que tomei:** manter a coleta sequencial; pedir uma medição do OCR em vez de confiar no olho; manter 10 s de pausa após comparar ganho e risco.
- **O que aprendi:** OCR com Tesseract, Livewire e paginação de API.
