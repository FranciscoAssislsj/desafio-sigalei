# Coletor de diários oficiais: Macapá (AP) e Fortaleza (CE)

**Intervalo coletado:** 30/09/2026 a 28/11/2026 (60 dias contando o dia da coleta, 28/11/2026, horário de Brasília).
**Resultado:** 78 edições: Macapá 39 (nº 5385–5423) e Fortaleza 39 (nº 18408–18446), todas normais; verificação com 0 erros.

## Como rodar

Requer Python 3.12+ e [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) com o idioma `por` no PATH.

```
pip install -r requirements.txt
python coletor.py      # últimos 60 dias contando hoje; ~70 min, quase tudo OCR
python verificar.py    # mesmo intervalo; termina com código 1 se houver problema
```

O coletor grava o intervalo em `dados/intervalo.json`, que o verificador lê. Opções: `--dias N`, `--fonte`, `--inicio`/`--fim` (repete uma coleta exata). Como o coletor só acrescenta linhas, apague o `dados/edicoes.jsonl` antes de coletar outra janela.

## Como cada fonte funciona

**Macapá** (WordPress + Livewire, uma aba por mês). Repito o `POST /livewire/update` com `setMonth`, usando o `wire:snapshot` e o token da página (que depende do cookie).
- A aba agrupa pela data do *post*, não da edição (a 5183-A, de novembro, aparece em dezembro): peço desde o mês anterior e filtro pela data do diário.
- A extra tem o mesmo `id` da normal; só o `-A` no título as diferencia.
- Muitos PDFs são só imagem: página com menos de 100 caracteres vai para o OCR (1.094 de 1.138 páginas). O acerto estabiliza em 150 dpi (~92%); usei 300 como margem.

**Fortaleza** (React + API JSON). `POST /api/search` por mês, paginado por `hasMoreItems`; o PDF já tem texto.
- Reenvios do mesmo arquivo (`18438 (1).pdf`, `18434-t.pdf`) são descartados pela chave (número, tipo, tamanho).
- Se o captcha (hoje desligado) ligar, o coletor para em vez de burlá-lo.
- Pausa de 10 s: com 5 s houve bloqueio, que responde HTTP 200 com HTML; por isso confiro o `Content-Type`.

**Tipos:** `-A` no título → `extra`; `s` no número ou "suplem" no nome → `suplemento`; "extra" no nome → `extra`; o resto → `normal`.

## Como sei que não faltou nenhuma edição

1. **Numeração sequencial:** sem buracos, e toda extra ou suplemento precisa da normal de mesmo número.
2. **Dias úteis sem edição** (a numeração não vê as pontas do intervalo): avisos em 12/10, 02/11 e 20/11 (feriados) e 30/10 (provável ponto facultativo, a confirmar). Num teste às 22h, a edição de Fortaleza do dia ainda não tinha saído, e só esse aviso percebeu.
3. **Duplicatas e texto ilegível:** mesma edição, URL ou texto; poucos caracteres por página; menos de 15% de palavras comuns.
4. **Sabotagem:** linha duplicada, linha apagada, texto vazio e texto de lixo fazem o verificador terminar com código 1.

## Saída

`dados/edicoes.jsonl`: acrescenta linhas sem reescrever o arquivo (coleta retomável) e não quebra com textos longos, como o CSV.

## O que ficou de fora e o que faria com mais tempo

- **Paralelismo:** para coletar muitos diários, poria o OCR (~55 dos 70 min) numa fila com workers.
- Usar a confiança do Tesseract para marcar páginas suspeitas.
- Calibrar o limite de palavras comuns com mais edições: nas 78 atuais, o texto bom fica entre 23% e 36%, e usei 15% como folga.
- Conferir a contagem com o RSS de Macapá e usar feriados municipais, para o aviso de dia útil virar erro.

## O que quebraria primeiro

O Livewire de Macapá: `snapshot` e `setMonth` são detalhes internos. Se mudarem, o coletor falha alto em vez de coletar errado.

## Parte mais frágil

A chave de reenvio de Fortaleza: dois documentos diferentes com o mesmo número e tamanho seriam fundidos em silêncio.

## Uso de IA

Usei o Claude Code em todo o projeto. A IA fez uma versão completa para validar a abordagem; depois reconstruímos tudo etapa por etapa (um PR por etapa), para que eu revisasse cada parte. Antes, investiguei as fontes no navegador e registrei as armadilhas em `notas.md`, que guiaram o código.

**O que cortei:**
- **Paralelismo:** traria muita complexidade para duas fontes; a coleta sequencial é mais simples e gentil com a fonte.
- **IA para analisar o texto**, principalmente de Macapá, onde o OCR às vezes lê valores errados: num diário oficial, ela pode "corrigir" para um CPF ou valor plausível e errado. Serviria, no máximo, para apontar páginas à revisão humana.
