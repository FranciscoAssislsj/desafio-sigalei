"""Dias sem expediente em cada cidade: por que um dia útil pode não ter diário.

Usado pelo verificar.py. Se um dia útil está sem edição e NÃO está aqui,
o verificador acusa ERRO (edição perdida).

Três tipos de dia sem expediente:
  1. Feriados nacionais: fixos por lei, valem nas duas cidades.
  2. Feriados estaduais e municipais: fixos, cada cidade tem os seus.
  3. Pontos facultativos por decreto: mudam todo ano (ex.: Dia do Servidor,
     28/10, costuma ser transferido para uma sexta). Não dá para prever:
     cada um entra aqui com o diário onde o decreto foi publicado.

Quando o verificador acusar um dia útil sem edição, procure nos diários
dos dias anteriores um decreto de feriado ou ponto facultativo. Se achar,
acrescente em DECRETOS com a fonte. Se não achar, a edição foi perdida.
"""

from datetime import date, timedelta

# 1. Nacionais (Lei 662/1949, Lei 6.802/1980 e Lei 14.759/2023), no formato (mês, dia).
NACIONAIS = {
    (1, 1): "Confraternização Universal",
    (4, 21): "Tiradentes",
    (5, 1): "Dia do Trabalho",
    (9, 7): "Independência",
    (10, 12): "Nossa Senhora Aparecida",
    (11, 2): "Finados",
    (11, 15): "Proclamação da República",
    (11, 20): "Consciência Negra",
    (12, 25): "Natal",
}

# 2. Estaduais e municipais, no formato (mês, dia).
LOCAIS = {
    "macapa": {
        (2, 4): "Aniversário de Macapá (municipal)",
        (3, 19): "São José, padroeiro do Amapá (estadual, Lei 667/2002)",
        (9, 13): "Criação do Território Federal do Amapá (estadual)",
    },
    "fortaleza": {
        (3, 19): "São José, padroeiro do Ceará",
        (3, 25): "Data Magna do Ceará (estadual)",
        (8, 15): "Nossa Senhora da Assunção (municipal, Lei 8.796/2003)",
    },
}

# 3. Pontos facultativos e transferências por decreto, com o diário que publicou o decreto.
DECRETOS = {
    "macapa": {
        date(2026, 10, 30): "Dia do Servidor transferido de 28/10 (decreto no diário 5399, de 21/10/2026)",
    },
    "fortaleza": {
        date(2026, 10, 30): "Dia do Servidor transferido de 28/10 (Decreto 16.735, diário 18425, de 26/10/2026)",
    },
}


def domingo_de_pascoa(ano):
    """Data da Páscoa no calendário gregoriano (algoritmo de Meeus/Jones/Butcher).

    Carnaval, Sexta-feira Santa e Corpus Christi são contados a partir dela.
    """
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


def moveis(ano):
    """Datas que mudam todo ano, contadas a partir da Páscoa."""
    pascoa = domingo_de_pascoa(ano)
    return {
        pascoa - timedelta(days=48): "Carnaval (segunda, ponto facultativo)",
        pascoa - timedelta(days=47): "Carnaval (terça, ponto facultativo)",
        pascoa - timedelta(days=2): "Sexta-feira Santa",
        pascoa + timedelta(days=60): "Corpus Christi (ponto facultativo)",
    }


def motivo_sem_expediente(fonte, dia):
    """Por que pode não haver diário neste dia? Devolve o nome do feriado, ou None."""
    if (dia.month, dia.day) in NACIONAIS:
        return NACIONAIS[(dia.month, dia.day)]
    if (dia.month, dia.day) in LOCAIS[fonte]:
        return LOCAIS[fonte][(dia.month, dia.day)]
    if dia in DECRETOS[fonte]:
        return DECRETOS[fonte][dia]
    return moveis(dia.year).get(dia)
