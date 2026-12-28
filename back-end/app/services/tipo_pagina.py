"""
Tipo de uma página do prontuário (ficha, audiometria, laboratório...) pelo texto do OCR.

Usado por `divergencia_pagina` para saber se uma folha continua o laudo da
anterior: o nome do paciente impresso só na primeira folha vale para a segunda.

Página que não se identifica sai como "outro"; quase sem texto, "em_branco".
"""
from __future__ import annotations

import re
from typing import Optional

# Tipo pelo título. Cada padrão é procurado primeiro no topo da página (onde
# fica o título); ali a ordem da lista desempata: o ASO cita os exames
# complementares, então é testado antes deles; o voucher costuma citar o próprio
# ASO, então vem antes do ASO. Sem título no topo, vale o termo que aparece
# PRIMEIRO no texto, não o primeiro da lista: o rodapé do laboratório cita
# "estados psicológicos" e a DB Diagnósticos lista o "R.T. Unidade
# Toxicológico", e pela ordem da lista esses rodapés venciam o conteúdo.
TIPOS: tuple[tuple[str, re.Pattern], ...] = tuple(
    (nome, re.compile(padrao, re.IGNORECASE | re.MULTILINE))
    for nome, padrao in (
        ("voucher", r"\bVOUCHER\b"),
        # A sigla sozinha só vale como título da linha ("## ASO", "ASO - Atestado...").
        # Solta no texto ela é e-mail ("imprimir o KIT (ASO e ficha médica)"),
        # comprovante de recebimento ou laudo que pede para anexar ao ASO.
        # "OCUPAC" tolera o OCR que troca o fim da palavra ("OCUPACIOHAL").
        ("aso", r"ATESTADO DE SA[ÚU]DE OCUPAC|MEDICAL HEALTH CERTIFICATE|^\W*ASO\W*(?:ATESTADO\b.*)?$"),
        ("ficha_clinica", r"FICHA (?:M[ÉE]DICA|CL[ÍI]NICA)|ANAMNESE|EXAME CL[ÍI]NICO"),
        ("audiometria", r"AUDIOMETRIA|AUDIOGRAMA"),
        ("acuidade_visual", r"ACUIDADE VISUAL|SNELLEN"),
        ("espirometria", r"ESPIROMETRIA|ESPIROGRAMA"),
        ("eletrocardiograma", r"ELETROCARDIOGRAMA|\bECG\b"),
        ("eletroencefalograma", r"ELETROENCEFALOGRAMA|\bEEG\b"),
        ("imagem", r"RAIO[\s-]?X|RADIOGRAFIA|\bRX\b|ULTRASSONOGRAFIA|TOMOGRAFIA"),
        ("toxicologico", r"TOXICOL[ÓO]GICO"),
        ("psicologico", r"PSICOL[ÓO]GIC|PSICOSSOCIAL"),
        # Além dos analitos, o que todo laudo de laboratório tem: o nome
        # "Laboratório", a faixa de referência e as linhas de material e método.
        # Sem isso hepatite, grupo sanguíneo e parasitológico caíam em "outro".
        ("laboratorio", r"HEMOGRAMA|LEUCOGRAMA|GLICOSE|\b(?:[MNPU]?G|MCG)\s*/\s*(?:DL|ML|L)\b|\bU/L\b"
                        r"|\bLABORAT[ÓO]RIO\b|VALOR(?:ES)?\s+DE\s+REFER[ÊE]NCIA|AN[ÁA]LISES\s+CL[ÍI]NICAS"
                        r"|PATOLOGIA\s+CL[ÍI]NICA|^\W*MATERIAL\s*\.*:|^\W*M[ÉE]TODO\s*\.*:"),
        ("encaminhamento", r"GUIA DE ENCAMINHAMENTO|REQUISI[ÇC][ÃA]O"),
    )
)
LINHAS_TOPO = 12
MIN_PALAVRAS = 5  # abaixo disso a página é tratada como em branco

# Cabeçalho de e-mail impresso (Outlook, Gmail): "De:", "Para:", "Enviado em:", "Assunto:".
_RE_CABECALHO_EMAIL = re.compile(
    r"^\W*(De|Para|Enviado em|Assunto|From|To|Sent|Subject)\s*:", re.IGNORECASE | re.MULTILINE
)

# O que prova um laudo toxicológico: o painel de drogas. A palavra "toxicológico"
# sozinha não prova, porque aparece no rodapé de laboratório (responsável técnico
# da unidade) e na lista de exames do pedido.
_DROGAS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (r"COCA[ÍI]NA", r"MACONHA|CANAB|\bTHC\b", r"ANFETAMINA", r"OPI[ÁA]CEO|MORFINA|CODE[ÍI]NA")
)
_RE_CUSTODIA = re.compile(r"JANELA DE DETEC|CADEIA DE CUST[ÓO]DIA", re.IGNORECASE)


def _e_toxicologico(texto: str) -> bool:
    drogas = sum(1 for p in _DROGAS if p.search(texto))
    return drogas >= 3 or (drogas >= 1 and bool(_RE_CUSTODIA.search(texto)))


# Títulos e marcas que o título principal (`TIPOS`) não cobre (STC-1377). Medido em
# 2.000 documentos de dezembro: sem eles, um em cada dez ficava com páginas do
# mesmo exame com tipos diferentes, porque uma delas caía em "outro". Valem
# depois de `TIPOS` no mesmo trecho; "radiologia" fica por último porque também é
# nome de clínica no cabeçalho de outros exames.
TITULOS_ALTERNATIVOS: tuple[tuple[str, re.Pattern], ...] = tuple(
    (nome, re.compile(padrao, re.IGNORECASE))
    for nome, padrao in (
        ("audiometria", r"AUDIOM[ÉE]TRIC|AUDIOL[ÓO]GIC|LOGOAUDIOMETR|IMITANCIOMETR|\bAUDI[ÔO]METRO\b|LIMIARES\s+TONA"),
        ("espirometria", r"ESPIROM[ÉE]TRIC|(?:PROVAS?|TESTES?|RELAT[ÓO]RIO)\s+(?:DE\s+)?FUN\w+\s+PULMONAR|PROVA\s+VENTILAT[ÓO]RIA"),
        ("eletrocardiograma", r"ELETROCARDIOGR[ÁA]F|\bECG|ERGOM[ÉE]TRIC"),
        ("eletroencefalograma", r"ELETROENCEFALOGR[ÁA]F|\bNEUROMAP|\bNEUROTEC|\bNEUROVIRTUAL|MAPEAMENTO\s+CEREBRAL"),
        ("acuidade_visual", r"\bISHIHARA|\bVISI[ÔO]METR|\bDALTONISMO|SENSO\s+CROM[ÁA]TICO|TESTE\s+DE\s+CORES"),
        ("psicologico", r"\bPALOGR[ÁA]F|ATEN[ÇC][ÃA]O\s+CONCENTRADA"),
        ("imagem", r"\bRAIOS[\s-]*X\b|\bRADIOL[ÓO]GI[CA]|PNEUMOCONIOSE"),
    )
)

# Traçado sem título: o que o OCR lê nele são os nomes das derivações.
_DERIVACOES = (
    ("eletrocardiograma", re.compile(r"\b(AVR|AVL|AVF|V[1-6])\b", re.IGNORECASE)),
    ("eletroencefalograma", re.compile(r"\b(FP[12]|F[3478]|C[34]|P[34]|O[12]|T[3-6])\b", re.IGNORECASE)),
)
MIN_DERIVACOES = 4
# A folha da curva da espirometria só traz as siglas das medidas.
_RE_CURVA_ESPIROMETRIA = (re.compile(r"\b(?:CVF|FVC)\b", re.IGNORECASE), re.compile(r"\b(?:VEF|FEV)\s*1?\b", re.IGNORECASE))
# Cabeçalho que o programa do EEG imprime em cada folha do traçado.
_RE_FOLHA_EEG = re.compile(r"REALIZA[ÇC][ÃA]O:.{0,30}ARQUIVO:\s*\d+_\d+", re.IGNORECASE | re.DOTALL)

# Fora do topo, o ASO só vale quando a linha é o título. Em frase, é citação: o
# comprovante de recebimento ("recebi a via correspondente ao meu Atestado de
# Saúde Ocupacional") e o protocolo de exames saíam como ASO.
_RE_TITULO_ASO = re.compile(
    r"^\W*(?:ASO\W*)?ATESTADO DE SA[ÚU]DE OCUPAC\w*\W*(?:ASO\W*)?(?:/.*)?$|^\W*ASO\W*$|^\W*MEDICAL HEALTH CERTIFICATE\W*$",
    re.IGNORECASE | re.MULTILINE,
)
_RE_COMPROVANTE = re.compile(r"\b(?:COMPROVANTE|PROTOCOLO|RECIBO)\s+DE\s+(?:RECEBIMENTO|ENTREGA)", re.IGNORECASE)
# Segunda folha do e-mail de agendamento da BR MED: cita um exame por parágrafo.
_RE_ORIENTACOES = re.compile(
    r"ORIENTA[ÇC][ÕO]ES\s+DE\s+PREPARO|FA[ÇC]A\s+USO\s+DE\s+[ÓO]CULOS,?\s+[ÉE]\s+NECESS[ÁA]RIO|SE\s+EXPOR\s+A\s+SONS\s+FORTES",
    re.IGNORECASE,
)
_RE_GMAIL = re.compile(r"^\W*(?:M\s+)?GMAIL\b", re.IGNORECASE | re.MULTILINE)

# Folha que só traz a assinatura da fonoaudióloga, com o carimbo digital: é a última do
# laudo de audiometria e saía como "outro" (23/12/2026).
_RE_FONOAUDIOLOGO = re.compile(r"FONOAUDI[ÓO]LOG[OA]|\bCRFA\b", re.IGNORECASE)
MAX_PALAVRAS_ASSINATURA = 100

# "FICHA MÉDICA" também é o cabeçalho que algumas clínicas põem em todo exame.
_RE_CABECALHO_FICHA = re.compile(r"FICHA (?:M[ÉE]DICA|CL[ÍI]NICA)", re.IGNORECASE)
_RE_CONTEUDO_FICHA = re.compile(
    r"ANAMNESE|EXAME\s+(?:F[ÍI]SICO|CL[ÍI]NICO)|PRESS[ÃA]O\s+ARTERIAL|ANTECEDENTES|HIST[ÓO]RI|MEDICAMENTO|\bFUMA",
    re.IGNORECASE,
)
_RE_TITULO_EXAME = re.compile(
    r"^\W*(?:TESTE|EXAME|LAUDO|AVALIA[ÇC][ÃA]O|RESULTADO)\s+(?:D[EO]\s+)?[^\n]{3,60}$", re.IGNORECASE | re.MULTILINE
)


def _primeiro(padroes: tuple[tuple[str, re.Pattern], ...], texto: str) -> Optional[str]:
    return next((nome for nome, padrao in padroes if padrao.search(texto)), None)


def _exame_sob_cabecalho_de_ficha(texto: str) -> Optional[str]:
    """O exame da página que só traz "FICHA MÉDICA" como cabeçalho. None se for ficha de verdade."""
    if not _RE_CABECALHO_FICHA.search(texto) or _RE_CONTEUDO_FICHA.search(texto):
        return None
    titulos = "\n".join(m.group(0) for m in _RE_TITULO_EXAME.finditer(texto))
    exames = tuple(t for t in TIPOS if t[0] not in ("voucher", "aso", "ficha_clinica", "encaminhamento"))
    return _primeiro(exames, titulos) or _primeiro(TITULOS_ALTERNATIVOS, titulos)


def _tracado(texto: str) -> Optional[str]:
    if _RE_FOLHA_EEG.search(texto):
        return "eletroencefalograma"
    for nome, padrao in _DERIVACOES:
        if len({m.group(1).upper() for m in padrao.finditer(texto)}) >= MIN_DERIVACOES:
            return nome
    if all(padrao.search(texto) for padrao in _RE_CURVA_ESPIROMETRIA):
        return "espirometria"
    return None


def _topo(texto: str) -> str:
    return "\n".join(texto.splitlines()[:LINHAS_TOPO])


def _papel_avulso(topo: str) -> bool:
    """E-mail impresso (cita ASO, ficha e exames, mas não é nenhum deles) ou recibo de entrega do ASO."""
    campos = {m.group(1).lower() for m in _RE_CABECALHO_EMAIL.finditer(topo)}
    return len(campos) >= 2 or bool(_RE_GMAIL.search(topo) or _RE_COMPROVANTE.search(topo))


def tipo_da_pagina(texto: str, palavras: int) -> str:
    if palavras < MIN_PALAVRAS:
        return "em_branco"
    topo = _topo(texto)
    if _papel_avulso(topo):
        return "outro"
    no_topo = _primeiro(TIPOS, topo)
    if no_topo in ("voucher", "aso"):
        return no_topo
    if _RE_ORIENTACOES.search(texto):
        return "outro"
    if _e_toxicologico(texto):
        return "toxicologico"  # laudo de laboratório: o topo diz "Laboratório", o painel prova o exame
    if no_topo == "ficha_clinica":
        return _exame_sob_cabecalho_de_ficha(texto) or no_topo
    if no_topo:
        return no_topo
    alternativo = _primeiro(TITULOS_ALTERNATIVOS, topo)
    if alternativo:
        return alternativo
    # Fora do topo, o termo mais acima na página; empate fica com a ordem da lista.
    achados = []
    for i, (nome, padrao) in enumerate(TIPOS):
        m = (_RE_TITULO_ASO if nome == "aso" else padrao).search(texto)
        if m:
            achados.append((m.start(), i, nome))
    if achados:
        return min(achados)[2]
    tipo = _tracado(texto) or _primeiro(TITULOS_ALTERNATIVOS, texto)
    if tipo is None and palavras <= MAX_PALAVRAS_ASSINATURA and _RE_FONOAUDIOLOGO.search(texto):
        tipo = "audiometria"
    return tipo or "outro"
