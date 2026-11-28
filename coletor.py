"""Coleta os diários oficiais de Macapá (AP) e Fortaleza (CE) num intervalo de datas."""

import html
import json
import re
import time
from datetime import date, datetime
from urllib.parse import quote

import requests

# ------------------------------------------------------------------
# Configurações
# ------------------------------------------------------------------

URL_MACAPA = "https://macapa.ap.gov.br"
URL_FORTALEZA = "https://diariooficial.fortaleza.ce.gov.br"

# Quanto esperar (em segundos) antes de cada tentativa de um pedido.
# Se a 1ª tentativa falhar, esperamos cada vez mais antes de tentar de novo.
ESPERAS = [10, 60, 120, 180]

# A sessão é o nosso "navegador": guarda os cookies entre um pedido e outro.
# Em Macapá o token fica preso ao cookie, por isso a sessão é obrigatória.
sessao = requests.Session()
sessao.headers["User-Agent"] = "coletor-diarios/1.0 (desafio tecnico)"


# ------------------------------------------------------------------
# Funções de apoio
# ------------------------------------------------------------------

def requisitar(metodo, url, tipo_esperado, **opcoes):
    """Faz um pedido ao site, com pausa antes e até 4 tentativas.

    metodo: "GET" (ler) ou "POST" (enviar dados).
    tipo_esperado: "html", "json" ou "pdf".

    Por que conferir o tipo? Um site pode responder "200 OK" com uma página
    de erro. Então o status 200 sozinho não garante que deu certo.
    """
    numero_tentativa = 1
    for espera in ESPERAS:
        time.sleep(espera)  # pausa para não sobrecarregar o site
        try:
            resposta = sessao.request(metodo, url, timeout=120, **opcoes)
        except requests.RequestException as erro:
            print(f"  tentativa {numero_tentativa}: erro de conexão: {erro}")
            numero_tentativa = numero_tentativa + 1
            continue

        tipo_recebido = resposta.headers.get("Content-Type", "")
        if resposta.status_code == 200 and tipo_esperado in tipo_recebido:
            return resposta  # deu certo

        print(f"  tentativa {numero_tentativa}: HTTP {resposta.status_code}, {tipo_recebido}")
        numero_tentativa = numero_tentativa + 1

    raise RuntimeError(f"Desisti depois de {len(ESPERAS)} tentativas: {url}")


def listar_meses(data_inicio, data_fim):
    """Devolve os meses entre duas datas. Ex.: [(2026, 9), (2026, 10), (2026, 11)]"""
    meses = []
    ano = data_inicio.year
    mes = data_inicio.month
    while (ano, mes) <= (data_fim.year, data_fim.month):
        meses.append((ano, mes))
        mes = mes + 1
        if mes == 13:  # passou de dezembro: vai para janeiro do ano seguinte
            mes = 1
            ano = ano + 1
    return meses


def primeiro_dia_do_mes_anterior(data):
    """Ex.: 2026-09-28 -> 2026-08-01"""
    if data.month == 1:
        return date(data.year - 1, 12, 1)
    return date(data.year, data.month - 1, 1)


# ------------------------------------------------------------------
# Macapá
#
# A página tem uma aba por mês. Clicar numa aba faz um POST para
# /livewire/update pedindo aquele mês. O código faz o mesmo POST.
#
# Armadilha: a aba agrupa pela data do post, não pela data da edição.
# Por isso pedimos desde o mês anterior ao início até o mês atual,
# e depois filtramos pela data de cada edição.
# ------------------------------------------------------------------

def listar_macapa(data_inicio, data_fim):
    # 1. Abre a página (GET) e pega o snapshot e o token que estão no HTML.
    pagina = requisitar("GET", URL_MACAPA + "/diarios-oficiais/", "html").text

    achado_snapshot = re.search(r'wire:snapshot="([^"]*)"', pagina)
    snapshot = html.unescape(achado_snapshot.group(1))  # troca &quot; por "

    achado_token = re.search(r'data-csrf="([^"]+)"', pagina)
    token = achado_token.group(1)

    # 2. Pede cada mês, como se clicasse em cada aba.
    edicoes = []
    mes_inicial = primeiro_dia_do_mes_anterior(data_inicio)
    for ano, mes in listar_meses(mes_inicial, date.today()):
        snapshot, itens = pedir_mes_macapa(snapshot, token, ano, mes)
        print(f"macapa {mes:02d}/{ano}: {len(itens)} itens na aba")

        # 3. Guarda só as edições cuja DATA está dentro do intervalo.
        for item in itens:
            edicao = montar_edicao_macapa(item)
            data_edicao = date.fromisoformat(edicao["data"])
            if data_inicio <= data_edicao <= data_fim:
                edicoes.append(edicao)
    return edicoes


def pedir_mes_macapa(snapshot, token, ano, mes):
    """Faz o POST que troca a aba de mês. Devolve o novo snapshot e os diários."""
    corpo = {
        "_token": token,
        "components": [{
            "snapshot": snapshot,
            "updates": {"year": str(ano)},
            "calls": [{"path": "", "method": "setMonth", "params": [f"{mes:02d}"]}],
        }],
    }
    resposta = requisitar("POST", URL_MACAPA + "/livewire/update", "json",
                          json=corpo, headers={"X-Livewire": "1"})

    # O snapshot da resposta é a "memória" que vai no próximo POST.
    novo_snapshot = resposta.json()["components"][0]["snapshot"]

    # O snapshot é um texto com outro JSON dentro: lemos ele de novo.
    dados = json.loads(novo_snapshot)["data"]

    # Conferência: veio mesmo o mês que pedimos? Melhor falhar do que coletar errado.
    if dados["year"] != str(ano) or dados["month"] != f"{mes:02d}":
        raise RuntimeError(f"Macapá devolveu {dados['month']}/{dados['year']}, mas pedi {mes:02d}/{ano}")

    # Formato Livewire: [lista, {"s":"arr"}]. A lista fica na posição 0.
    # E cada diário vem como [diario, {"s":"arr"}]: de novo, posição 0.
    itens = []
    for par in dados["tabDiaries"][0]:
        itens.append(par[0])
    return novo_snapshot, itens


def montar_edicao_macapa(item):
    """Converte um diário da lista no nosso formato.

    Exemplo de item:
      {"id": "5223", "date": "27/01/2026",
       "title": "DIÁRIO OFICIAL Nº: 5223-A-27/01/2026", "link": "https://.../....pdf"}

    A extra tem o MESMO id da normal ("5223"). Só o título mostra o "-A".
    """
    # "27/01/2026" -> data de verdade -> "2026-01-27"
    data_edicao = datetime.strptime(item["date"], "%d/%m/%Y").date()

    # Procura no título: números, hífen, UMA letra, hífen, dia e barra. Ex.: "5223-A-27/"
    letra_extra = re.search(r"\d+-([A-Z])-\d{2}/", item["title"])

    if letra_extra:
        numero = item["id"] + "-" + letra_extra.group(1)  # ex.: "5223-A"
        tipo = "extra"
    else:
        numero = item["id"]
        tipo = "normal"

    return {
        "fonte": "macapa",
        "data": data_edicao.isoformat(),
        "numero": numero,
        "tipo": tipo,
        "tipo_original": item["title"],
        "url": item["link"],  # nunca montar a URL: usar o link que o site dá
    }


# ------------------------------------------------------------------
# Fortaleza
#
# O site é um app em React que busca os dados numa API JSON:
#   POST /api/search  {"ano": "2026", "mes": "11", "page": 1, ...}
# Não precisa de token nem cookie. A resposta vem em páginas.
#
# Armadilha: a fonte tem reenvios do mesmo arquivo com outro nome
# ("18438.pdf" e "18438 (1).pdf", mesmo tamanho). Guardamos só um.
# ------------------------------------------------------------------

def listar_fortaleza(data_inicio, data_fim):
    # 1. Se o site passar a exigir captcha, paramos. Não vamos tentar burlar.
    captcha = requisitar("GET", URL_FORTALEZA + "/api/captcha-required", "json").json()
    if captcha["required"]:
        raise RuntimeError("Fortaleza passou a exigir captcha. Coleta interrompida: registre o ocorrido.")

    edicoes = []
    ja_vistas = set()  # "caderninho" das edições já guardadas, para achar reenvios

    # 2. Para cada mês, pede página por página até acabar.
    for ano, mes in listar_meses(data_inicio, data_fim):
        pagina = 1
        while True:
            resultado = buscar_pagina_fortaleza(ano, mes, pagina)
            print(f"fortaleza {mes:02d}/{ano} pág {pagina}: {len(resultado['entries'])} itens")

            for item in resultado["entries"]:
                edicao, tamanho = montar_edicao_fortaleza(item["entry"])

                # 3. Guarda só as edições cuja DATA está dentro do intervalo.
                data_edicao = date.fromisoformat(edicao["data"])
                if data_edicao < data_inicio or data_edicao > data_fim:
                    continue  # fora do intervalo: pula para o próximo item

                # 4. Mesmo número + mesmo tipo + mesmo tamanho = reenvio. Pula.
                chave = (edicao["numero"], edicao["tipo"], tamanho)
                if chave in ja_vistas:
                    print(f"  ignorando reenvio: {edicao['tipo_original']}")
                    continue
                ja_vistas.add(chave)
                edicoes.append(edicao)

            # Ainda tem página? Se não, acabou este mês.
            if not resultado["pagination"]["hasMoreItems"]:
                break
            pagina = pagina + 1

    return edicoes


def buscar_pagina_fortaleza(ano, mes, pagina):
    """Faz o mesmo POST que o site faz ao pesquisar um mês. Devolve a parte "list"."""
    corpo = {
        "ano": str(ano),
        "mes": f"{mes:02d}",  # 9 -> "09"
        "nrDom": "",
        "conteudo": "",
        "captcha": "",
        "page": pagina,
        "pageSize": 30,
    }
    resposta = requisitar("POST", URL_FORTALEZA + "/api/search", "json", json=corpo)
    return resposta.json()["list"]


def montar_edicao_fortaleza(item):
    """Converte um item da API no nosso formato. Devolve (edicao, tamanho_do_arquivo).

    Exemplo de item:
      {"id": "6ae932f6-...", "name": "25112026 - 18444.pdf", "nrDiarioOficial": "18444",
       "dataPublicacao": "2026-11-25T00:00:00", "sizeInBytes": 1168373}
    """
    numero = item["nrDiarioOficial"]
    nome_arquivo = item["name"]

    # Descobre o tipo olhando o número e o nome do arquivo.
    if numero.endswith("s") or "suplem" in nome_arquivo.lower():
        tipo = "suplemento"
        numero = numero.rstrip("s")  # "18243s" -> "18243"
    elif "extra" in nome_arquivo.lower():
        tipo = "extra"
    else:
        tipo = "normal"

    edicao = {
        "fonte": "fortaleza",
        "data": item["dataPublicacao"][:10],  # pega os 10 primeiros: "2026-11-25T00:00:00" -> "2026-11-25"
        "numero": numero,
        "tipo": tipo,
        "tipo_original": nome_arquivo,
        # Endereço do PDF, igual ao que o site usa. O quote() troca espaços por %20.
        "url": URL_FORTALEZA + "/api/nodes/" + item["id"] + "/content?name=" + quote(nome_arquivo),
    }
    return edicao, item["sizeInBytes"]


# ------------------------------------------------------------------
# Teste rápido (temporário): roda só quando executamos "python coletor.py"
# ------------------------------------------------------------------

if __name__ == "__main__":
    edicoes = listar_fortaleza(date(2026, 9, 28), date(2026, 11, 26))
    for edicao in edicoes:
        print(edicao["data"], edicao["numero"], edicao["tipo"], edicao["tipo_original"])
    print("Total:", len(edicoes))
