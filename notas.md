# Notas da investigação (Etapa 1)

Estas notas contam **o que eu descobri** olhando os dois sites antes de escrever código.
Cada parte tem: o que é, como eu vi, e o que isso muda no código.

---

## 0. Palavras que aparecem nestas notas

| Palavra | O que quer dizer, do jeito simples |
|---|---|
| **GET** | Pedido que **lê** algo. Os dados vão na própria URL (ex.: `?year=2026`). Dá para abrir na barra de endereço. |
| **POST** | Pedido que **envia** dados. Eles vão escondidos no "corpo" do pedido (no DevTools: aba **Payload**). Não dá para abrir na barra de endereço. |
| **JSON** | Texto organizado em chaves e valores, tipo `{"date": "26/11/2026"}`. O Python transforma isso em dicionário. |
| **Cookie** | Um "crachá" que o site entrega ao navegador para reconhecer a mesma visita depois. |
| **Token (CSRF)** | Uma senha descartável que o site exige em cada POST, para provar que o pedido veio da página dele. |
| **Snapshot** | A "memória" da página de Macapá: um texto que diz em que mês estou e quais diários aparecem. |
| **Paginação** | Quando a resposta vem em pedaços (página 1, 2, 3...) e eu tenho que pedir um de cada vez. |
| **OCR** | Ler o texto de uma **imagem** (PDF escaneado). Faço com o programa Tesseract. |
| **DevTools** | As ferramentas do navegador que abrem com **F12**. |

---

## 1. Como espiar um site (vale para os dois)

1. Abra o site no Chrome.
2. Aperte **F12** → clique na aba **Network** (Rede).
3. Clique no filtro **Fetch/XHR**. Ele mostra só os pedidos de dados e esconde imagens, CSS etc.
4. Faça algo no site, como trocar de mês ou pesquisar. Um pedido novo aparece na lista.
5. Clique nesse pedido e olhe as abas:
   - **Headers** → o endereço (URL) e se é GET ou POST.
   - **Payload** → o que foi enviado.
   - **Response** → o que o site devolveu. **É aqui que estão os dados.**

> Dica: para ver o HTML cru de uma página, digite `view-source:` antes da URL.
> Em Macapá o **Ctrl+U não funciona** porque o site usa esse atalho para acessibilidade.

---

## 2. Macapá — https://macapa.ap.gov.br/diarios-oficiais/

### 2.1 O que é o site
- WordPress com **Livewire**: a página troca o conteúdo sem recarregar.
- Ela abre sempre no **mês atual** (novembro/2026).
- Trocar de aba de mês dispara um POST para `https://macapa.ap.gov.br/livewire/update`.

### 2.2 Como pedir a lista de um mês (passo a passo)

**Passo 1. Abrir a página (GET) e pegar duas coisas do HTML:**
- o **snapshot**, que fica no atributo `wire:snapshot` (só existe **um** na página);
- o **token**, que fica no atributo `data-csrf`.

O snapshot vem com `&quot;` no lugar das aspas. Para desfazer isso, uso `html.unescape`.

**Passo 2. Pedir o mês (POST em `/livewire/update`) enviando:**
- `_token` → o token do passo 1;
- `snapshot` → o snapshot;
- `calls` → a ação `setMonth` com o número do mês. Exemplo: `params: ["9"]` = setembro.

**Passo 3. Para o próximo mês, usar o snapshot que veio na RESPOSTA anterior.**
O servidor não lembra em que mês eu estou. Quem carrega essa memória é o snapshot, e eu tenho
que devolvê-lo a cada pedido.

**Por que usar `requests.Session()`:** o token fica preso ao cookie. Nas duas visitas que fiz,
o token era o mesmo porque o cookie era o mesmo. A Session guarda o cookie entre um pedido e outro.

### 2.3 Onde estão os dados na resposta
- A lista se chama `tabDiaries` e fica **dentro do snapshot** da resposta.
  O snapshot é um texto que tem outro JSON dentro, então preciso ler o JSON **duas vezes**.
- O Livewire guarda listas assim: `[dados, {"s":"arr"}]`. Uso só a **posição 0**.
  O `{"s":"arr"}` é só uma etiqueta e eu ignoro.
- Cada diário tem:
  - `id` → número da edição
  - `date` → data no formato `dd/mm/aaaa`
  - `title` → título (é onde aparece o `-A` da edição extra)
  - `link` → endereço do PDF, **já pronto**
- A lista vem do **mais novo para o mais antigo**.
- `snapshot.data.month` e `snapshot.data.year` dizem qual mês veio. Dá para **conferir no código**
  se veio o mês que eu pedi.
- Textos como `Á` (= Á) e `\/` (= /) parecem estranhos, mas o Python resolve sozinho ao ler o JSON.

### 2.4 Armadilhas (e o que fazer no código)

**Armadilha 1. A aba do mês nem sempre bate com a data da edição.**
- O que vi: na aba **DEZ/2025** aparecem as edições 5183, 5183-A e 5184, que são de **novembro**.
- Por quê: a aba usa a data em que o post foi publicado, não a data da edição.
- ✅ No código:
  - pedir as abas desde **um mês antes** do início até o **mês atual**;
  - depois **filtrar pela `date` de cada diário**.
  - Ir até o mês atual é **necessário**, porque vi edições caindo no mês seguinte.
  - Começar um mês antes é por **segurança**. Não vi o caso, mas custa só 1 pedido a mais.
  - Resumindo: o mês só diz **qual aba pedir**. Quem decide se a edição entra é a `date`.

**Armadilha 2. A edição extra tem o mesmo `id` da normal.**
- O que vi: em 27/01/2026 existem duas edições com `id` 5223.
- ✅ No código: olhar o `title`. Se tiver **`-A`**, é extra.

**Armadilha 3. Os nomes dos PDFs não seguem um padrão.**
- O que vi: `Diario-Oficial-5383-28.09.2026.pdf` e `Diario-5394-14.10.2026.pdf`.
- ✅ No código: **nunca montar** a URL do PDF. Usar sempre o `link` que vem no `tabDiaries`.

**Armadilha 4. Alguns PDFs são só imagem (escaneados).**
- O que vi:
  - a 5383 tem texto, cerca de 4.000 caracteres por página;
  - a 5392 tem **0 caracteres** (40 páginas, 37 MB).
- ✅ No código: se a página vier sem texto, usar **OCR (Tesseract)**.
- ⚠️ Cuidado: no Chrome, o Ctrl+F **acha** palavras na 5392 porque o Chrome faz OCR sozinho.
  No PDF baixado não há texto. **Teste sempre com o PyMuPDF**, nunca pelo navegador.

### 2.5 Como conferir a contagem (RSS)
- Endereço: `https://macapa.ap.gov.br/diarios-oficiais/feed/?paged=N`. São 10 itens por página e cerca de 244 páginas.
- Traz só `title`, `pubDate` e o `link` da **página do post** (não do PDF).
- ✅ Serve para **conferir quantas edições existem**, não para coletar.
- O `pubDate` é a data do post, não a da edição. É isso que faz uma edição cair na aba errada (Armadilha 1).

### 2.6 Macapá em 4 passos
1. Abro a página e pego o **snapshot** e o **token**.
2. Para cada mês, peço a aba com **`setMonth`**.
3. Filtro pela **`date`** de cada diário (não pela aba).
4. Baixo o PDF pelo **`link`**.

---

## 3. Fortaleza — https://diariooficial.fortaleza.ce.gov.br/

### 3.1 O que é o site
- É um app em **React**: o HTML da página vem quase vazio, e os dados chegam depois, por uma API.
- Achei os endereços com **F12 → Network → Fetch/XHR**, recarregando a página e fazendo uma pesquisa.
- **Não precisa** de token nem de cookie (bem mais simples que Macapá).

### 3.2 Endereços da API

| Pedido | Tipo | Para que serve | Abre no navegador? |
|---|---|---|---|
| `/api/years` | GET | lista os anos | Sim |
| `/api/months?year=2026` | GET | lista os meses de um ano | Sim |
| `/api/captcha-required` | GET | diz se o captcha está ligado | Sim |
| `/api/search` | POST | **lista as edições de um mês** | Não (é POST) |

### 3.3 Como pedir a lista de um mês (passo a passo)

**Passo 1. Conferir o captcha:** abrir `/api/captcha-required`.
Se `required` for `true`, **parar com uma mensagem clara**. Resolver captcha automaticamente seria burlar o site.

**Passo 2. POST em `/api/search`** enviando este JSON:
```json
{"ano": "2026", "mes": "11", "nrDom": "", "conteudo": "", "captcha": "", "page": 1, "pageSize": 30}
```

**Passo 3. Paginar:** repetir com `page` + 1 enquanto `list.pagination.hasMoreItems` for `true`.

### 3.4 Onde estão os dados na resposta
- A lista fica em `list.entries`, e cada item tem os dados dentro de `entry`:
  - `id` → código interno (usado para baixar o PDF)
  - `name` → nome do arquivo, ex.: `25112026 - 18444.pdf`
  - `nrDiarioOficial` → número da edição
  - `dataPublicacao` → data, no formato `2026-11-26T00:00:00`
    (é diferente de Macapá, que usa `26/11/2026`; vou ter que converter as duas para o mesmo formato)
- O PDF é baixado em: `/api/nodes/{id}/content?name={name}`

### 3.5 Armadilhas (e o que fazer no código)

**Armadilha 1. Reenvios duplicados.**
- O que vi: `18438` e `18438 (1)`; `18434` e `18434-t`. Mesmo número e **mesmo tamanho**.
- ✅ No código: se o número e o tamanho forem iguais, é reenvio → guardar **só um**.

**Armadilha 2. Suplementos.** 🔁 *conferir de novo no site*
- O número vem com `s` no final (ex.: `18243s`) e o nome começa com "Suplemento".
- ✅ No código: `s` no número ou "suplem" no nome → tipo **suplemento**.

**Armadilha 3. Firewall (WAF).**
- Com muitos pedidos rápidos, o site pode responder com uma página "Sua solicitação foi negada".
- Quando testei, **não consegui reproduzir** (provavelmente por causa do cache do navegador).
- ✅ No código: fazer uma **pausa** entre os pedidos e conferir se a resposta é mesmo JSON
  (o status 200 sozinho não garante que deu certo).

### 3.6 Fortaleza em 4 passos
1. Confiro se o **captcha** está desligado.
2. Para cada mês, faço o POST em **`/api/search`**, página por página.
3. Filtro pela **data** e descarto os **reenvios**.
4. Baixo o PDF por **`/api/nodes/{id}/content`**.

---

## 4. As duas fontes lado a lado

| | Macapá | Fortaleza |
|---|---|---|
| Tipo de site | WordPress + Livewire | React + API JSON |
| Como listar | POST `/livewire/update` com `setMonth` | POST `/api/search` |
| Precisa de token/cookie? | **Sim** (token + Session) | Não |
| Onde vem a lista | `tabDiaries`, dentro do snapshot | `list.entries[].entry` |
| Formato da data | `26/11/2026` | `2026-11-26T00:00:00` |
| Paginação | não (1 aba = 1 mês) | sim (`hasMoreItems`) |
| Edição extra | `-A` no `title` | `s` no número = suplemento |
| Maior armadilha | aba ≠ data da edição | reenvios duplicados |
| PDF | `link` pronto | montar com `id` + `name` |
| Precisa de OCR? | **Sim**, em alguns | Não (já tem texto) |
