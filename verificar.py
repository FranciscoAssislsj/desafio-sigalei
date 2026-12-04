"""Verifica se a coleta em dados/edicoes.jsonl está completa e utilizável.

Como usar:
    python verificar.py                     # usa o intervalo da última coleta (dados/intervalo.json)
    python verificar.py --arquivo outro.jsonl
    python verificar.py --inicio 2026-09-30 --fim 2026-11-28   # intervalo fixo
    python verificar.py --sem-rss           # não confere Macapá pelo RSS (sem internet)

ERRO  = problema de verdade. Se houver algum, o script termina com código 1.
AVISO = algo para uma pessoa conferir (a edição de hoje ainda vai sair?).
INFO  = só informa (ex.: dia útil sem edição porque foi feriado).
"""

import argparse
import hashlib
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

import requests

from feriados import motivo_sem_expediente

# RSS de Macapá: um segundo caminho até a lista de edições, independente do
# Livewire usado pelo coletor. 10 itens por página, do post mais novo ao mais antigo.
URL_RSS_MACAPA = "https://macapa.ap.gov.br/diarios-oficiais/feed/?paged={}"
LIMITE_PAGINAS_RSS = 60
# Título do item. Ex.: "DIÁRIO OFICIAL Nº: 5427-03/12/2026" ou "... 5223-A-27/01/2026"
TITULO_RSS = re.compile(r"(\d+(?:-[A-Z])?)-(\d{2}/\d{2}/\d{4})")

CAMPOS_OBRIGATORIOS = ["fonte", "data", "numero", "tipo", "tipo_original", "url", "texto", "paginas", "coletado_em"]
TIPOS_VALIDOS = ["normal", "extra", "suplemento"]

# Palavras que aparecem muito em qualquer texto em português.
# Num texto legível, elas são uma boa parte das palavras (uns 30%).
# Em lixo de OCR ou texto com acentuação quebrada, quase somem.
PALAVRAS_COMUNS = ["de", "a", "o", "que", "e", "do", "da", "em", "para", "com", "no", "na",
                   "os", "as", "dos", "das", "por", "ao", "nos", "se", "ou", "art"]

MINIMO_CARACTERES_POR_PAGINA = 300
MINIMO_FRACAO_PALAVRAS_COMUNS = 0.15  # 15%

# Listas onde as checagens vão anotando o que encontram.
erros = []
avisos = []
infos = []


# ------------------------------------------------------------------
# Funções de apoio
# ------------------------------------------------------------------

def descrever(edicao):
    """Texto curto para identificar a edição nas mensagens. Ex.: 'macapa 5421 2026-11-25'"""
    return f"{edicao.get('fonte')} {edicao.get('numero')} {edicao.get('data')}"


def numero_base(numero):
    """Só a parte numérica do começo. Ex.: '5223-A' -> 5223"""
    return int(re.match(r"\d+", numero).group())


def campos_vazios(edicao):
    """Devolve a lista dos campos obrigatórios que estão faltando ou vazios."""
    vazios = []
    for campo in CAMPOS_OBRIGATORIOS:
        if edicao.get(campo) in (None, ""):
            vazios.append(campo)
    return vazios


def fracao_de_palavras_comuns(texto):
    """De todas as palavras do texto, que fração está na lista PALAVRAS_COMUNS? (de 0.0 a 1.0)"""
    palavras = re.findall(r"[a-zà-ú]+", texto.lower())
    if len(palavras) == 0:
        return 0.0

    comuns = 0
    for palavra in palavras:
        if palavra in PALAVRAS_COMUNS:
            comuns = comuns + 1
    return comuns / len(palavras)


def ler_edicoes(caminho):
    """Lê o arquivo JSONL: cada linha vira um dicionário."""
    edicoes = []
    with open(caminho, encoding="utf-8") as arquivo:
        for linha in arquivo:
            edicoes.append(json.loads(linha))
    return edicoes


# ------------------------------------------------------------------
# Checagens
# ------------------------------------------------------------------

def checar_campos(edicoes, inicio, fim):
    """Cada registro tem todos os campos, tipo válido, data no intervalo e fuso horário?"""
    for edicao in edicoes:
        vazios = campos_vazios(edicao)
        if vazios:
            erros.append(f"{descrever(edicao)}: campos vazios {vazios}")
            continue  # sem os campos, não dá para fazer as outras checagens

        if edicao["tipo"] not in TIPOS_VALIDOS:
            erros.append(f"{descrever(edicao)}: tipo inválido {edicao['tipo']!r}")

        data_edicao = date.fromisoformat(edicao["data"])
        if data_edicao < inicio or data_edicao > fim:
            erros.append(f"{descrever(edicao)}: data fora do intervalo")

        coletado_em = datetime.fromisoformat(edicao["coletado_em"])
        if coletado_em.tzinfo is None:
            erros.append(f"{descrever(edicao)}: coletado_em sem fuso horário")


def checar_duplicatas(edicoes):
    """A mesma edição, a mesma URL ou o mesmo texto aparecem mais de uma vez?"""
    por_edicao = {}  # (fonte, numero, tipo) -> lista de edições com essa chave
    por_url = {}     # url -> lista de edições com essa url
    por_texto = {}   # "impressão digital" do texto -> lista de edições

    for edicao in edicoes:
        chave_edicao = (edicao["fonte"], edicao["numero"], edicao["tipo"])
        # O hash transforma o texto inteiro num código curto: textos iguais = códigos iguais.
        chave_texto = hashlib.sha256(edicao["texto"].encode()).hexdigest()

        por_edicao.setdefault(chave_edicao, []).append(edicao)
        por_url.setdefault(edicao["url"], []).append(edicao)
        por_texto.setdefault(chave_texto, []).append(edicao)

    reportar_repetidos("edição repetida", por_edicao)
    reportar_repetidos("URL repetida", por_url)
    reportar_repetidos("texto idêntico", por_texto)


def reportar_repetidos(descricao, grupos):
    """Se algum grupo tem mais de uma edição, é repetição: anota o erro."""
    for lista in grupos.values():
        if len(lista) > 1:
            quais = []
            for edicao in lista:
                quais.append(edicao["fonte"] + " " + edicao["numero"])
            erros.append(f"{descricao} ({len(lista)}x): {quais}")


def checar_numeracao(edicoes_da_fonte, fonte):
    """As edições são numeradas em sequência. Um buraco na sequência = edição faltando."""
    numeros = set()
    for edicao in edicoes_da_fonte:
        numeros.add(numero_base(edicao["numero"]))

    # Do menor ao maior número: algum ficou de fora?
    faltando = []
    for numero in range(min(numeros), max(numeros) + 1):
        if numero not in numeros:
            faltando.append(numero)
    if faltando:
        erros.append(f"{fonte}: números faltando na sequência {faltando}")

    # Toda extra/suplemento acompanha uma edição normal de mesmo número.
    numeros_normais = set()
    for edicao in edicoes_da_fonte:
        if edicao["tipo"] == "normal":
            numeros_normais.add(numero_base(edicao["numero"]))

    for edicao in edicoes_da_fonte:
        if edicao["tipo"] != "normal" and numero_base(edicao["numero"]) not in numeros_normais:
            erros.append(f"{fonte} {edicao['numero']}: {edicao['tipo']} sem a edição normal de mesmo número")


def checar_dias_uteis(edicoes_da_fonte, fonte, inicio, fim):
    """Todo dia útil sem edição precisa de um motivo (feriado ou decreto).

    A numeração não percebe se falta a primeira ou a última edição do
    intervalo. Esta checagem percebe: cada dia útil sem edição é
      - INFO,  se for feriado ou ponto facultativo conhecido (feriados.py);
      - AVISO, se for o dia da coleta (a edição pode sair mais tarde);
      - ERRO,  se não houver motivo: a edição foi perdida.
    """
    datas_com_edicao = set()
    for edicao in edicoes_da_fonte:
        datas_com_edicao.add(edicao["data"])

    # Dia da coleta mais recente, no horário de Brasília (o coletado_em já vem com fuso).
    dia_da_coleta = max(datetime.fromisoformat(e["coletado_em"]).date() for e in edicoes_da_fonte)

    feriados, sem_motivo = [], []
    dia = inicio
    while dia <= fim:
        eh_dia_util = dia.weekday() < 5  # 0 = segunda ... 4 = sexta
        if eh_dia_util and dia.isoformat() not in datas_com_edicao:
            motivo = motivo_sem_expediente(fonte, dia)
            if motivo:
                feriados.append(f"{dia:%d/%m} {motivo}")
            elif dia >= dia_da_coleta:
                avisos.append(f"{fonte}: sem edição em {dia:%d/%m}, dia da coleta: ainda pode sair, rode de novo amanhã")
            else:
                sem_motivo.append(f"{dia:%d/%m}")
        dia = dia + timedelta(days=1)

    if feriados:
        infos.append(f"{fonte}: dias úteis sem edição, todos com motivo: {'; '.join(feriados)}")
    if sem_motivo:
        erros.append(f"{fonte}: dias úteis sem edição e sem feriado conhecido: {', '.join(sem_motivo)} "
                     "(edição perdida, ou decreto que falta em feriados.py)")


def listar_rss_macapa(inicio, fim):
    """Lê o RSS de Macapá e devolve {número: data} das edições do intervalo.

    O RSS vem em ordem de POST, não de edição (uma edição pode ser postada
    dias depois). Por isso filtro pela data do título e só paro quando uma
    página inteira é anterior ao intervalo.
    """
    no_intervalo = {}
    for pagina in range(1, LIMITE_PAGINAS_RSS + 1):
        time.sleep(2)  # pausa para não sobrecarregar o site
        resposta = requests.get(URL_RSS_MACAPA.format(pagina), timeout=60,
                                headers={"User-Agent": "verificador-diarios/1.0 (desafio tecnico)"})
        resposta.raise_for_status()
        # Mesmo cuidado do coletor: 200 com uma página HTML de erro não é RSS.
        if "xml" not in resposta.headers.get("Content-Type", ""):
            raise RuntimeError(f"página {pagina} do RSS não veio em XML")

        itens = ET.fromstring(resposta.content).findall("./channel/item")
        if not itens:
            break  # acabaram as páginas

        alguma_no_intervalo_ou_depois = False
        for item in itens:
            titulo = item.findtext("title", "")
            encontrado = TITULO_RSS.search(titulo)
            if not encontrado:
                avisos.append(f"macapa: título do RSS fora do padrão, confira: {titulo!r}")
                continue
            numero = encontrado.group(1)
            data_edicao = datetime.strptime(encontrado.group(2), "%d/%m/%Y").date()
            if data_edicao >= inicio:
                alguma_no_intervalo_ou_depois = True
            if inicio <= data_edicao <= fim:
                no_intervalo[numero] = data_edicao.isoformat()

        if not alguma_no_intervalo_ou_depois:
            return no_intervalo  # página toda anterior ao intervalo: já vimos tudo

    raise RuntimeError(f"passei de {LIMITE_PAGINAS_RSS} páginas sem chegar ao início do intervalo")


def checar_rss_macapa(edicoes_da_fonte, inicio, fim):
    """Compara a coleta (feita pelo Livewire) com a lista do RSS (outro caminho).

    Só no RSS   = o site publicou e o coletor não pegou: ERRO.
    Só na coleta = o RSS não listou (pode ser falha do RSS): AVISO.
    """
    try:
        rss = listar_rss_macapa(inicio, fim)
    except (requests.RequestException, ET.ParseError, RuntimeError) as erro:
        avisos.append(f"macapa: não consegui conferir pelo RSS ({erro})")
        return

    coletadas = {}
    for edicao in edicoes_da_fonte:
        coletadas[edicao["numero"]] = edicao["data"]

    so_no_rss = sorted(set(rss) - set(coletadas))
    so_na_coleta = sorted(set(coletadas) - set(rss))
    datas_diferentes = sorted(n for n in set(rss) & set(coletadas) if rss[n] != coletadas[n])

    print(f"macapa: RSS lista {len(rss)} edições no intervalo, a coleta tem {len(coletadas)}")
    if so_no_rss:
        erros.append(f"macapa: no RSS e não coletadas {so_no_rss}")
    if so_na_coleta:
        avisos.append(f"macapa: coletadas e ausentes do RSS, confira {so_na_coleta}")
    if datas_diferentes:
        erros.append(f"macapa: data diferente entre RSS e coleta {datas_diferentes}")


def checar_texto(edicoes):
    """O texto foi extraído e parece português legível?"""
    for edicao in edicoes:
        # Pouco texto por página = extração falhou (ex.: PDF só imagem sem OCR).
        caracteres_por_pagina = len(edicao["texto"]) / edicao["paginas"]
        if caracteres_por_pagina < MINIMO_CARACTERES_POR_PAGINA:
            erros.append(f"{descrever(edicao)}: texto curto demais ({caracteres_por_pagina:.0f} caracteres/página)")

        # Poucas palavras comuns = texto ilegível (lixo de OCR, acentos quebrados).
        fracao = fracao_de_palavras_comuns(edicao["texto"])
        if fracao < MINIMO_FRACAO_PALAVRAS_COMUNS:
            erros.append(f"{descrever(edicao)}: texto parece ilegível ({fracao:.0%} de palavras comuns)")

        # Páginas quase vazias: pode ser página em branco de verdade, então é só AVISO.
        paginas_vazias = 0
        for texto_da_pagina in edicao["texto"].split("\f"):
            if len(texto_da_pagina.strip()) < 50:
                paginas_vazias = paginas_vazias + 1
        if paginas_vazias > 0:
            avisos.append(f"{descrever(edicao)}: {paginas_vazias} de {edicao['paginas']} páginas quase sem texto")


def imprimir_resumo(edicoes_da_fonte, fonte):
    """Ex.: macapa: 40 edições {'normal': 40}, números 5383 a 5422"""
    contagem_por_tipo = {}
    numeros = []
    for edicao in edicoes_da_fonte:
        contagem_por_tipo[edicao["tipo"]] = contagem_por_tipo.get(edicao["tipo"], 0) + 1
        numeros.append(numero_base(edicao["numero"]))
    print(f"{fonte}: {len(edicoes_da_fonte)} edições {contagem_por_tipo}, números {min(numeros)} a {max(numeros)}")


# ------------------------------------------------------------------
# Programa principal
# ------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Verifica a coleta de diários oficiais.")
    parser.add_argument("--inicio", type=date.fromisoformat, help="padrão: o da última coleta")
    parser.add_argument("--fim", type=date.fromisoformat, help="padrão: o da última coleta")
    parser.add_argument("--arquivo", default="dados/edicoes.jsonl")
    parser.add_argument("--intervalo", default="dados/intervalo.json", help="intervalo gravado pelo coletor.py")
    parser.add_argument("--sem-rss", action="store_true", help="não confere Macapá pelo RSS (precisa de internet)")
    args = parser.parse_args()

    # Sem --inicio/--fim, usa o mesmo intervalo que o coletor.py usou.
    inicio, fim = args.inicio, args.fim
    if inicio is None or fim is None:
        try:
            with open(args.intervalo, encoding="utf-8") as arquivo:
                gravado = json.load(arquivo)
        except FileNotFoundError:
            sys.exit(f"{args.intervalo} não existe: rode o coletor.py antes ou passe --inicio e --fim")
        inicio = inicio or date.fromisoformat(gravado["inicio"])
        fim = fim or date.fromisoformat(gravado["fim"])

    todas = ler_edicoes(args.arquivo)
    print(f"{len(todas)} edições em {args.arquivo}, intervalo {inicio} a {fim}\n")

    # 1. Formato de cada registro.
    checar_campos(todas, inicio, fim)

    # As próximas checagens só fazem sentido com registros completos.
    completas = []
    for edicao in todas:
        if not campos_vazios(edicao):
            completas.append(edicao)

    # 2. Duplicatas.
    checar_duplicatas(completas)

    # 3. Completude, fonte por fonte.
    for fonte in ["macapa", "fortaleza"]:
        da_fonte = []
        for edicao in completas:
            if edicao["fonte"] == fonte:
                da_fonte.append(edicao)
        if not da_fonte:
            # Pode ser coleta com --fonte de propósito, ou a fonte respondendo lista vazia.
            avisos.append(f"{fonte}: nenhuma edição no arquivo (coletou só a outra fonte? se não, a fonte quebrou)")
            continue
        checar_numeracao(da_fonte, fonte)
        checar_dias_uteis(da_fonte, fonte, inicio, fim)
        imprimir_resumo(da_fonte, fonte)
        if fonte == "macapa" and not args.sem_rss:
            checar_rss_macapa(da_fonte, inicio, fim)

    # 4. Qualidade do texto.
    checar_texto(completas)

    # Resultado final.
    print()
    for info in infos:
        print("INFO ", info)
    for aviso in avisos:
        print("AVISO", aviso)
    for erro in erros:
        print("ERRO ", erro)
    print(f"\n{len(erros)} erros, {len(avisos)} avisos")

    if erros:
        sys.exit(1)  # código 1 = encontrou problema
    sys.exit(0)      # código 0 = tudo certo


if __name__ == "__main__":
    main()
