# Coletor de diários oficiais: Macapá (AP) e Fortaleza (CE)

**Intervalo:** 30/09/2026 a 28/11/2026 (60 dias até a coleta, horário de Brasília).
**Resultado:** 78 edições normais (Macapá 5385–5423, Fortaleza 18408–18446), sem erros na verificação.

## Como rodar

Requer Python 3.12+ e [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki), que lê texto em imagens, com o idioma `por` no PATH.

```
pip install -r requirements.txt
python coletor.py      # últimos 60 dias (~70 min)
python verificar.py    # termina com erro (código 1) se achar problema
```

Opções: `--inicio`/`--fim`, `--dias N`, `--fonte`; `--sem-rss` no verificador. Apague `dados/edicoes.jsonl` antes de outro período.

**Saída:** JSONL (um JSON por linha): permite retomar uma coleta interrompida e, ao contrário do CSV, aguenta textos longos.

## Como cada fonte funciona

**Macapá:** cada aba de mês dispara um pedido interno do Livewire (`POST /livewire/update` com `setMonth`), que repito com o `wire:snapshot` e o token.
- A aba agrupa pela data de postagem (a 5183-A, de novembro, está em dezembro): peço desde o mês anterior e filtro pela data do diário.
- Página com menos de 100 caracteres é imagem e passa pelo OCR, a leitura do texto.

**Fortaleza:** peço os dados da API do site mês a mês (`/api/search`), página por página; o PDF já tem texto.
- Reenvios (`18438 (1).pdf`) são descartados: mesmo número, tipo e tamanho indicam o mesmo documento.
- Pausa de 10 s entre pedidos: com 5 s, o site bloqueou com uma página de erro disfarçada de "OK"; por isso confiro se veio JSON ou PDF.

**Tipos:** `-A` no título ou "extra" no nome → `extra`; `s` no número ou "suplem" → `suplemento`; o resto → `normal`.

## Como sei que não faltou nenhuma edição

1. **Numeração sequencial:** sem buracos, e toda extra ou suplemento precisa da normal de mesmo número.
2. **Dias úteis:** a numeração não percebe falta no primeiro ou no último dia. Por isso, todo dia útil sem edição precisa de feriado ou decreto cadastrado no `feriados.py`; senão, é erro. Aqui, os quatro dias têm motivo: 12/10, 02/11, 20/11 e 30/10.
3. **RSS de Macapá:** lista de publicações do site, independente das abas; edição no RSS e não coletada é erro. As 39 batem.
4. **Duplicatas e texto ilegível:** mesma edição, endereço ou texto; pouco texto por página; menos de 15% de palavras comuns.
5. **Sabotagem:** estraguei a coleta de propósito (linha duplicada ou apagada, texto vazio ou com lixo), e o verificador acusou todos.

## O que ficou de fora e o que faria com mais tempo

- **Paralelismo:** com muitos diários, dividir o OCR (~55 dos 70 min) entre vários processos.
- **Testes automáticos e checagem diária das fontes:** descobrir que um site mudou antes de a coleta falhar.
- **Docker:** Python e Tesseract empacotados, rodando igual em qualquer máquina.
- Coletar extras e suplementos reais, para provar a classificação.

## O que quebraria primeiro

Na **falha que avisa**, o coletor para com erro: incomoda, mas ninguém usa dado errado. Na **falha silenciosa**, ele termina normalmente com edições faltando. Por isso o coletor para quando algo foge do esperado, e o verificador procura o que escapar.

- **Macapá deve quebrar primeiro:** `wire:snapshot`, token e `setMonth` são peças internas do site e mudam em qualquer atualização; aí o coletor para e diz o que sumiu. Na falha silenciosa, uma edição postada mais de um mês depois fica fora das abas pedidas, mas o RSS e os dias úteis a acusam.
- **Fortaleza:** a API é interna e pode mudar sem aviso; campo renomeado, bloqueio, captcha ou novo endereço do PDF param o coletor. A falha silenciosa seria a busca vir vazia, e o verificador avisa.

## Parte mais frágil

Dois pontos continuariam silenciosos:
- **Macapá, o OCR** (96% das páginas): o verificador pega texto ilegível, mas não um CPF ou valor lido errado.
- **Fortaleza, a regra de reenvio:** dois documentos diferentes com mesmo número e tamanho virariam um só; o hash (impressão digital) do arquivo resolveria.

## Uso de IA

Usei o Claude Code em todo o projeto: a IA fez uma primeira versão completa; depois a reconstruímos em etapas, revisando cada uma. Antes, investiguei as fontes e anotei as armadilhas em `notas.md`, que guiaram o código.

**O que cortei:** o paralelismo da primeira versão (complexo demais para duas fontes) e a IA para analisar o texto, que poderia "corrigir" o OCR para um valor plausível e errado.
