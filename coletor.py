"""Coleta os diários oficiais de Macapá (AP) e Fortaleza (CE) num intervalo de datas.

Como usar:
    python coletor.py                       # últimos 60 dias, contando hoje
    python coletor.py --dias 30             # outra janela
    python coletor.py --fonte macapa        # só uma fonte
    python coletor.py --inicio 2026-09-30 --fim 2026-11-28   # intervalo fixo

Cada edição vira uma linha no arquivo dados/edicoes.jsonl.
O intervalo usado fica em dados/intervalo.json (o verificar.py lê de lá).
Se rodar de novo, só coleta as edições que ainda não estão no arquivo.
"""

import argparse
import html
import json
import re
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pymupdf
import requests

# ------------------------------------------------------------------
# Configurações
# ------------------------------------------------------------------

URL_MACAPA = "https://macapa.ap.gov.br"
URL_FORTALEZA = "https://diariooficial.fortaleza.ce.gov.br"

# Onde os PDFs baixados ficam guardados (não vai para o GitHub: está no .gitignore)
PASTA_PDFS = Path("pdfs")

# O resultado da coleta: uma edição por linha (este vai para o GitHub)
ARQUIVO_SAIDA = Path("dados/edicoes.jsonl")
ARQUIVO_INTERVALO = Path("dados/intervalo.json")

# Horário de Brasília, para o campo "coletado_em" (ex.: 2026-11-28T21:13:01-03:00)
FUSO_BRASILIA = ZoneInfo("America/Sao_Paulo")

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
    achado_token = re.search(r'data-csrf="([^"]+)"', pagina)
    # Se o site mudou, para com uma mensagem que diz o que sumiu (e não um erro do Python).
    if not achado_snapshot or not achado_token:
        raise RuntimeError("Macapá mudou: a página não tem mais o wire:snapshot ou o data-csrf do Livewire")
    snapshot = html.unescape(achado_snapshot.group(1))  # troca &quot; por "
    token = achado_token.group(1)

    # 2. Pede cada mês, como se clicasse em cada aba, até o mês de hoje no horário
    #    de Brasília (o relógio da máquina pode estar em outro fuso na virada do mês).
    edicoes = []
    mes_inicial = primeiro_dia_do_mes_anterior(data_inicio)
    hoje_em_brasilia = datetime.now(FUSO_BRASILIA).date()
    for ano, mes in listar_meses(mes_inicial, hoje_em_brasilia):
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
# PDF e texto
# ------------------------------------------------------------------

def baixar_pdf(edicao):
    """Baixa o PDF só se ainda não estiver no disco. Devolve o caminho do arquivo.

    Exemplo de caminho: pdfs/macapa/2026-10-09_5392_normal.pdf
    """
    nome = edicao["data"] + "_" + edicao["numero"] + "_" + edicao["tipo"] + ".pdf"
    caminho = PASTA_PDFS / edicao["fonte"] / nome

    # "Cache": se já baixamos antes, não baixa de novo.
    # Assim, se a coleta parar no meio, dá para continuar de onde parou.
    if not caminho.exists():
        caminho.parent.mkdir(parents=True, exist_ok=True)  # cria a pasta, se não existir
        resposta = requisitar("GET", edicao["url"], "pdf")
        caminho.write_bytes(resposta.content)  # grava o PDF no disco
    return caminho


def extrair_texto(caminho_pdf):
    """Extrai o texto de todas as páginas. Devolve (texto, total_de_paginas, paginas_com_ocr).

    As páginas ficam separadas pelo caractere \\f (quebra de página).

    Macapá publica PDFs escaneados: alguns já têm texto embutido, outros são
    só imagem. Se uma página vier quase sem texto, usamos OCR nela.
    """
    textos_das_paginas = []
    paginas_com_ocr = 0

    documento = pymupdf.open(caminho_pdf)
    for pagina in documento:
        texto = pagina.get_text()  # tenta ler o texto que já está no PDF

        # Menos de 100 letras numa página de diário = provavelmente é só imagem.
        if len(texto.strip()) < 100:
            texto = ler_com_ocr(pagina)
            paginas_com_ocr = paginas_com_ocr + 1

        textos_das_paginas.append(texto)
    total_de_paginas = len(documento)
    documento.close()

    # Junta as páginas num texto só, com \f entre uma página e outra.
    return "\f".join(textos_das_paginas), total_de_paginas, paginas_com_ocr


def ler_com_ocr(pagina):
    """Transforma a página em imagem e pede para o Tesseract ler o texto.

    O Tesseract precisa estar instalado e no PATH. Chamamos o programa
    direto porque ele mantém as colunas do diário na ordem certa
    (o OCR embutido do PyMuPDF misturava as colunas).
    """
    # 1. "Fotografa" a página em 300 dpi (boa nitidez para o OCR) e gera um PNG.
    imagem_png = pagina.get_pixmap(dpi=300).tobytes("png")

    # 2. Roda o programa tesseract, como se fosse no terminal:
    #    "-" "-" = lê a imagem da entrada e escreve o texto na saída; "-l por" = português.
    resultado = subprocess.run(
        ["tesseract", "-", "-", "-l", "por"],
        input=imagem_png,
        capture_output=True,
        check=True,  # se o tesseract der erro, o Python para e avisa
    )
    return resultado.stdout.decode("utf-8")


# ------------------------------------------------------------------
# Arquivo de saída
# ------------------------------------------------------------------

def urls_ja_coletadas():
    """Lê o arquivo de saída (se existir) e devolve as URLs que já estão lá.

    Serve para não coletar a mesma edição duas vezes quando rodamos de novo.
    """
    urls = set()
    if ARQUIVO_SAIDA.exists():
        with open(ARQUIVO_SAIDA, encoding="utf-8") as arquivo:
            for linha in arquivo:
                edicao = json.loads(linha)
                urls.add(edicao["url"])
    return urls


# ------------------------------------------------------------------
# Programa principal
# ------------------------------------------------------------------

def main():
    # 1. Lê o que foi digitado no terminal. Tudo é opcional:
    #    sem nada, coleta os últimos 60 dias contando hoje (horário de Brasília).
    #    type=date.fromisoformat transforma "2026-09-30" numa data de verdade.
    parser = argparse.ArgumentParser(description="Coleta diários oficiais de Macapá e Fortaleza.")
    parser.add_argument("--dias", type=int, default=60, help="tamanho da janela em dias (padrão: 60)")
    parser.add_argument("--inicio", type=date.fromisoformat, help="data inicial fixa, ex.: 2026-09-30")
    parser.add_argument("--fim", type=date.fromisoformat, help="data final fixa (padrão: hoje)")
    parser.add_argument("--fonte", choices=["macapa", "fortaleza"], help="coletar só uma fonte")
    args = parser.parse_args()

    # 2. Calcula o intervalo. "60 dias contando hoje": hoje e os 59 dias anteriores.
    #    Ex.: fim = 28/11 -> inicio = 28/11 - 59 dias = 30/09.
    fim = args.fim or datetime.now(FUSO_BRASILIA).date()
    inicio = args.inicio or fim - timedelta(days=args.dias - 1)
    print(f"Intervalo: {inicio} a {fim}")

    # Guarda o intervalo para o verificar.py (e para conferir o README).
    ARQUIVO_INTERVALO.parent.mkdir(exist_ok=True)
    ARQUIVO_INTERVALO.write_text(json.dumps({"inicio": inicio.isoformat(), "fim": fim.isoformat()}), encoding="utf-8")

    # 3. Lista as edições de cada fonte (sem --fonte, faz as duas).
    edicoes = []
    if args.fonte is None or args.fonte == "macapa":
        edicoes = edicoes + listar_macapa(inicio, fim)
    if args.fonte is None or args.fonte == "fortaleza":
        edicoes = edicoes + listar_fortaleza(inicio, fim)
    print(f"{len(edicoes)} edições listadas")

    # 4. Para cada edição que ainda não está no arquivo: baixa, extrai o texto e grava.
    ARQUIVO_SAIDA.parent.mkdir(exist_ok=True)  # cria a pasta "dados", se não existir
    ja_coletadas = urls_ja_coletadas()

    # "a" = append: escreve no FIM do arquivo, sem apagar o que já estava lá.
    with open(ARQUIVO_SAIDA, "a", encoding="utf-8") as saida:
        for edicao in edicoes:
            if edicao["url"] in ja_coletadas:
                continue  # já coletada numa rodada anterior: pula

            print(f"coletando {edicao['fonte']} {edicao['numero']} {edicao['data']} ({edicao['tipo']})")
            caminho_pdf = baixar_pdf(edicao)
            texto, paginas, paginas_ocr = extrair_texto(caminho_pdf)

            # Completa o dicionário da edição com o texto e as informações da coleta.
            edicao["texto"] = texto
            edicao["paginas"] = paginas
            edicao["paginas_ocr"] = paginas_ocr  # quantas páginas vieram do OCR (texto menos confiável)
            edicao["coletado_em"] = datetime.now(FUSO_BRASILIA).isoformat(timespec="seconds")

            # Uma linha = um JSON. ensure_ascii=False mantém os acentos legíveis (á em vez de á).
            saida.write(json.dumps(edicao, ensure_ascii=False) + "\n")
            saida.flush()  # grava já no disco: se o programa cair, o que foi coletado não se perde


# Só roda o main() quando executamos "python coletor.py" no terminal.
if __name__ == "__main__":
    main()
