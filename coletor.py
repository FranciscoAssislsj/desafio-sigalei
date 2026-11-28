"""Coleta os diários oficiais de Macapá (AP) e Fortaleza (CE) num intervalo de datas."""

import html
import json
import re
import time
from datetime import date, datetime

import requests

# ------------------------------------------------------------------
# Configurações
# ------------------------------------------------------------------

URL_MACAPA = "https://macapa.ap.gov.br"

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
# Teste rápido (temporário): roda só quando executamos "python coletor.py"
# ------------------------------------------------------------------

if __name__ == "__main__":
    edicoes = listar_macapa(date(2026, 9, 28), date(2026, 11, 26))
    for edicao in edicoes:
        print(edicao["data"], edicao["numero"], edicao["tipo"], edicao["url"])
    print("Total:", len(edicoes))
