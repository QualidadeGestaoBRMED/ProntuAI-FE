"""
Onde cada exame da tabela de comparação aparece no documento.

Era da rota `/localizacoes`; saiu dela para a edição de páginas (`edicao_paginas`)
perguntar a mesma coisa: em que página está o laudo de cada exame.
"""
from __future__ import annotations

from typing import Any

from app.services import layout_ocr, normalidade_exames, workflow_service


def nomes_do_resultado(exame: str) -> set[str]:
    """Os nomes com que o laudo imprime o resultado do exame de um parâmetro só, como a leitura de valores os procura:
    o laudo de TRIGLICERÍDEOS se chama "TRIGLICÉRIDES", e o clique caía só na lista do ASO (15/12/2026)."""
    chaves = normalidade_exames.parametros_do_exame(exame)
    if len(chaves) != 1:
        return set()
    return {workflow_service._normalizar_busca(nome) for nome in normalidade_exames.PARAMETROS[chaves[0]].nomes}


def linhas_dos_exames(
    linhas: list[layout_ocr.LinhaPosicionada],
    payload: dict[str, Any],
) -> tuple[dict[str, list[layout_ocr.LinhaPosicionada]], set[int]]:
    """Todas as linhas onde cada exame da tabela aparece, na ordem da tela (o laudo primeiro), e as páginas de lista
    (ASO, voucher). O exame que não aparece fica com a lista vazia."""
    detalhes = (payload.get("analysis_details") or {}).get("match_confidence") or []
    lido_no_ocr = {d.get("exame"): d.get("ocr_match") for d in detalhes if isinstance(d, dict)}

    normalizadas = layout_ocr.normalizar_linhas(linhas, workflow_service._normalizar_busca)
    termos: dict[str, set[str]] = {}
    for item in payload.get("tabela_comparacao") or []:
        exame = item.get("exame") if isinstance(item, dict) else None
        if exame and exame not in termos:
            termos[exame] = workflow_service.termos_do_exame(exame, lido_no_ocr.get(exame)) | nomes_do_resultado(exame)
    paginas_lista = layout_ocr.paginas_de_lista(linhas, normalizadas, termos.values())
    titulos = {exame: layout_ocr.titulos_do_exame(workflow_service._normalizar_busca(exame)) for exame in termos}
    linhas_lista = layout_ocr.linhas_de_lista(normalizadas, [(termos[e], titulos[e]) for e in termos])
    achadas = {
        exame: layout_ocr.achar_linhas(
            linhas,
            normalizadas,
            termos_do_exame,
            paginas_lista,
            titulos[exame],
            layout_ocr.titulos_principais_do_exame(workflow_service._normalizar_busca(exame)),
            linhas_lista,
        )
        for exame, termos_do_exame in termos.items()
    }
    return achadas, paginas_lista


def localizar_exames(
    linhas: list[layout_ocr.LinhaPosicionada],
    payload: dict[str, Any],
) -> tuple[list[dict], set[int]]:
    """Onde cada exame da tabela de comparação aparece, na ordem da tela, e as páginas de lista (ASO, voucher)."""
    achadas, paginas_lista = linhas_dos_exames(linhas, payload)
    exames = [
        {
            "exame": exame,
            "ocorrencias": [
                {"pagina": linha.pagina, "caixas": [layout_ocr.caixa_json(linha.caixa)]}
                for linha in do_exame[: layout_ocr.MAX_OCORRENCIAS]
            ],
        }
        for exame, do_exame in achadas.items()
        if do_exame
    ]
    return exames, paginas_lista
