"""
Edição das páginas do PDF pelo revisor, na Checagem (STC-1411): mudar a ordem e excluir páginas.

O texto lido pelo OCR e a posição das linhas acompanham o arquivo: tudo sai daqui já na numeração nova, e o clique no
exame, a busca e os avisos por página continuam apontando para a página certa. Nada é lido de novo: sem OCR, sem OpenAI
e sem BRNET.

A regra da análise:

- só mudou a ordem: o veredito é o mesmo, com os números de página trocados;
- saiu página: a análise é refeita sobre o texto que ficou, com as mesmas regras do envio
  (`workflow_service.aplicar_regras_do_laudo`). O exame cujo laudo estava na página excluída deixa de ser encontrado
  (`_marcar_laudos_excluidos`), e o status da IA acompanha.

O PDF guardado não muda (decisão de 29/12/2026): continua o reordenado no envio, completo, e é ele que vai para o Drive.
A edição é só a `ordem` em `result_payload.edicao_paginas`, com as páginas do arquivo que aparecem e em que posição, e o
PDF editado é montado na leitura (`pdf_editado`). O log diz quem, quando, que página era e de que tipo.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any, Optional

from app.services import identidade_laudo, layout_ocr, localizacao_exames, reordenacao_paginas
from app.services import validacao_service, workflow_service

REGRA_AJUSTE = "pagina_excluida"
# O que as regras do envio anotam em cada exame: sai antes de refazer a análise, e as regras anotam de novo.
_ANOTACOES = ("evidencia", "linha_origem", "data_antiga", "data_divergente", "outra_pessoa")


class EdicaoInvalida(ValueError):
    """A ordem pedida não serve para o documento. A mensagem vai para a tela."""


class EdicaoImpossivel(RuntimeError):
    """O documento não pode ser editado. A mensagem vai para a tela."""


@dataclass
class Edicao:
    markdown: str
    layout: Optional[dict]
    payload: dict
    exames_ocr: list[str]
    excluidas: list[dict]
    # Exames que eram encontrados e deixaram de ser.
    exames_sem_laudo: list[str]
    paginas_antes: int


# ---------------------------------------------------------------------------
# Leitura: o que a tela de edição mostra
# ---------------------------------------------------------------------------

def _payload(document: Any) -> dict:
    return document.result_payload if isinstance(document.result_payload, dict) else {}


def versao(payload: Any) -> int:
    """Quantas edições o documento já teve."""
    edicao = payload.get("edicao_paginas") if isinstance(payload, dict) else None
    return int(edicao.get("versao") or 0) if isinstance(edicao, dict) else 0


def ordem_no_arquivo(payload: Any) -> Optional[list[int]]:
    """A página do arquivo guardado que está em cada posição do documento editado. None quando ninguém editou."""
    edicao = payload.get("edicao_paginas") if isinstance(payload, dict) else None
    return edicao.get("ordem") if isinstance(edicao, dict) else None


def pdf_editado(payload: Any, conteudo: bytes) -> Optional[bytes]:
    """O PDF como o revisor deixou, montado a partir do arquivo guardado. None quando ninguém editou."""
    ordem = ordem_no_arquivo(payload)
    return reordenacao_paginas.reordenar_pdf(conteudo, ordem, parcial=True) if ordem else None


def bloqueio(document: Any) -> Optional[str]:
    """Por que o documento não pode ser editado, ou None. Depois da decisão do revisor o PDF já seguiu (Drive, médico)."""
    if document.reviewed_by:
        return "O documento já foi revisado e não pode mais ser editado."
    if document.origem or document.validation_status not in ("pending", "validated", "rejected"):
        return "Só documentos que aguardam a Checagem podem ser editados."
    if document.archived_at:
        return "O PDF foi arquivado e não pode mais ser editado."
    if reordenacao_paginas._dividir(document.ocr_markdown or "") is None:
        return "A leitura deste documento não separa as páginas, e ele não pode ser editado."
    if (_payload(document).get("reordenacao_paginas") or {}).get("arquivo_reordenado") is False:
        return "Este PDF não pode ser regravado."
    return None


def tipos_das_paginas(payload: dict, markdown: str) -> list[str]:
    """O tipo de cada página do documento como está agora."""
    divisao = reordenacao_paginas._dividir(markdown)
    if divisao is None:
        return []
    total = len(divisao[1])
    reordenacao = payload.get("reordenacao_paginas") or {}
    ordem, tipos = reordenacao.get("ordem") or [], reordenacao.get("tipos") or []
    if len(ordem) == total and max(ordem) <= len(tipos):
        return [tipos[original - 1] for original in ordem]
    paginas = [reordenacao_paginas._texto_e_palavras(divisao[1][n]) for n in range(1, total + 1)]
    return reordenacao_paginas.classificar_paginas(
        paginas, [reordenacao_paginas.numeracao_impressa(texto) for texto, _ in paginas]
    )


def _linhas(markdown: str) -> list[layout_ocr.LinhaPosicionada]:
    """As linhas do texto com a página de cada uma. Sai dos marcadores, sem a posição gravada: vale também para o
    documento lido antes de ela existir."""
    pagina, caixas = 1, []
    for bruta in markdown.split("\n"):
        marcador = reordenacao_paginas._RE_PAGINA.search(bruta)
        if marcador:
            pagina = int(marcador.group(1))
        linha = bruta.strip()
        if linha and not layout_ocr._RE_COMENTARIO.match(linha):
            caixas.append([pagina, 0, 0, 0, 0])
    return layout_ocr.alinhar(markdown, {"versao": layout_ocr.VERSAO, "linhas": caixas}) or []


def exames_por_pagina(payload: dict, markdown: str) -> dict[int, list[str]]:
    """Página -> exames encontrados cujo laudo começa nela. A tela avisa antes de excluir."""
    encontrados = {i.get("exame") for i in _comparativo(payload) if i.get("status") in ("encontrado", "extra_no_ocr")}
    achadas, paginas_lista = localizacao_exames.linhas_dos_exames(_linhas(markdown), payload)
    saida: dict[int, list[str]] = {}
    for exame, linhas in achadas.items():
        laudo = next((l for l in linhas if l.pagina not in paginas_lista), None)
        if laudo and exame in encontrados:
            saida.setdefault(laudo.pagina, []).append(exame)
    return saida


# ---------------------------------------------------------------------------
# Edição
# ---------------------------------------------------------------------------

def _comparativo(payload: dict) -> list[dict]:
    return [i for i in payload.get("tabela_comparacao") or [] if isinstance(i, dict) and i.get("exame")]


def _cpf(payload: dict) -> Optional[str]:
    digitos = re.sub(r"\D", "", str(payload.get("cpf_processado") or ""))
    return digitos if len(digitos) == 11 else None


def _layout_editado(layout: Optional[dict], ordem: list[int]) -> Optional[dict]:
    if not isinstance(layout, dict):
        return None
    nova = {original: novo for novo, original in enumerate(ordem, start=1)}
    editado = {**layout, "linhas": reordenacao_paginas.renumerar_layout(layout.get("linhas") or [], ordem, parcial=True)}
    if isinstance(layout.get("marcas"), dict):
        # Marca lida na imagem de uma página que saiu não vale mais.
        editado["marcas"] = {
            nome: {**marca, "pagina": nova[marca["pagina"]]} if isinstance(marca, dict) and marca.get("pagina") else marca
            for nome, marca in layout["marcas"].items()
            if not (isinstance(marca, dict) and marca.get("pagina") and marca["pagina"] not in nova)
        }
    return editado


def _marcar_laudos_excluidos(
    comparativo: list[dict], payload: dict, markdown: str, ordem: list[int], exames_brnet: list[str]
) -> None:
    """
    O exame encontrado cujo laudo estava em página excluída vira faltante, no lugar; o que o BRNET não pediu sai da
    tabela. As regras do envio, que rodam depois, sozinhas não bastam: exame sem marca de laudo no catálogo continuaria
    encontrado sem aparecer mais em lugar nenhum. Elas ainda recuperam o exame que tenha outro laudo no que ficou.

    O laudo saiu quando nenhuma linha fora das listas (ASO, voucher) sobrou com o exame, ou quando o título saiu e o que
    sobrou é só citação no meio do texto. Na dúvida, falta: quem excluiu está com o documento aberto, e liberar sem o
    laudo é pior do que pedir a conferência.
    """
    achadas, paginas_lista = localizacao_exames.linhas_dos_exames(_linhas(markdown), payload)
    ficaram = set(ordem)
    for item in list(comparativo):
        if item.get("status") not in ("encontrado", "extra_no_ocr"):
            continue
        todas = achadas.get(item["exame"], [])
        antes = [l for l in todas if l.pagina not in paginas_lista] or todas
        # A anamnese do exame é o questionário, não o laudo.
        antes = [l for l in antes if "ANAMNESE" not in l.texto.upper()] or antes
        depois = [l for l in antes if l.pagina in ficaram]
        if len(depois) == len(antes):
            continue
        laudo = antes[0]
        if depois and (laudo.pagina in ficaram or not laudo.cabecalho or any(l.cabecalho for l in depois)):
            continue
        if not validacao_service.foi_pedido(item["exame"], exames_brnet):
            comparativo[:] = [i for i in comparativo if i is not item]
            continue
        item["status"] = "faltante"
        item["justificativa"] = f"O laudo de '{item['exame']}' estava em página excluída na edição do documento."
        item["ajuste"] = {"regra": REGRA_AJUSTE, "antes": "encontrado"}


def _exames_ocr_que_ficaram(exames_ocr: list[str], antes: str, depois: str) -> list[str]:
    textos = [f" {workflow_service._normalizar_busca(t)} " for t in (antes, depois)]

    def _citado(exame: str, texto: str) -> bool:
        return any(f" {t} " in texto for t in workflow_service.termos_do_exame(exame))

    return [e for e in exames_ocr if _citado(e, textos[1]) or not _citado(e, textos[0])]


def _trocar_motivo(texto: Any, antes: str, depois: str) -> Any:
    """A mensagem da IA com o motivo "outra pessoa" novo: ele cita a página."""
    if not isinstance(texto, str):
        return texto
    if antes and antes in texto:
        texto = texto.replace(antes, depois)
    elif depois:
        texto = f"{texto} {depois}"
    return " ".join(texto.split())


def _trocar_motivo_no_payload(payload: dict, antes: str, depois: str) -> None:
    for chave in ("mensagem", "decisao_final", "analise_comparacao"):
        if payload.get(chave):
            payload[chave] = _trocar_motivo(payload[chave], antes, depois)
    validacao = payload.get("validation_result")
    if isinstance(validacao, dict) and validacao.get("analysis"):
        validacao["analysis"] = _trocar_motivo(validacao["analysis"], antes, depois)


def _pessoas(payload: dict) -> list[dict]:
    return (payload.get("analysis_details") or {}).get("outra_pessoa") or []


def _so_a_ordem(payload: dict, ordem: list[int]) -> dict:
    """O mesmo resultado, com os números de página trocados."""
    nova = {original: novo for novo, original in enumerate(ordem, start=1)}
    editado = reordenacao_paginas._trocar_paginas({k: v for k, v in payload.items() if k != "reordenacao_paginas"}, nova)
    if "reordenacao_paginas" in payload:
        editado["reordenacao_paginas"] = payload["reordenacao_paginas"]
    if _pessoas(payload):
        antes = identidade_laudo.motivo_rejeicao(_pessoas(payload))
        if antes in str((payload.get("validation_result") or {}).get("analysis") or ""):
            _trocar_motivo_no_payload(editado, antes, identidade_laudo.motivo_rejeicao(_pessoas(editado)))
    return editado


def _reanalisar(payload: dict, antes: str, depois: str, ordem: list[int], run_id: str) -> dict:
    """O resultado refeito sobre o texto que ficou."""
    editado = copy.deepcopy(payload)
    exames_brnet = payload.get("exames_brnet") or []
    exames_ocr = _exames_ocr_que_ficaram(payload.get("exames_ocr") or [], antes, depois)
    cpf, nome = _cpf(payload), payload.get("patient_name")
    detalhes = editado.get("analysis_details") or {}
    validacao = editado.setdefault("validation_result", {})

    if not _comparativo(payload):
        # Sem a grade do BRNET não há exame para comparar: só o aviso de outra pessoa muda.
        pessoas, motivo = workflow_service._outra_pessoa_sem_brnet(depois, cpf, nome, exames_ocr, run_id)
        motivo_antes = identidade_laudo.motivo_rejeicao(_pessoas(payload)) if _pessoas(payload) else ""
        detalhes.pop("outra_pessoa", None)
        if pessoas:
            detalhes["outra_pessoa"] = pessoas
        editado["analysis_details"] = detalhes
        validacao["outra_pessoa"] = bool(pessoas) and identidade_laudo.REJEITA
        _trocar_motivo_no_payload(editado, motivo_antes, motivo or "")
        editado["exames_ocr"] = exames_ocr
        return editado

    comparativo = [{k: v for k, v in i.items() if k not in _ANOTACOES} for i in copy.deepcopy(_comparativo(payload))]
    for item in comparativo:
        # Recuperado pelo conteúdo do laudo: volta a faltante, e a regra recupera de novo se o conteúdo ficou.
        if (item.get("ajuste") or {}).get("regra") == "conteudo_do_laudo":
            item["status"] = item.pop("ajuste").get("antes") or "faltante"
    _marcar_laudos_excluidos(comparativo, payload, antes, ordem, exames_brnet)

    resultado = {"exames_comparativo": comparativo}
    workflow_service._refazer_veredito(resultado)
    regras = workflow_service.aplicar_regras_do_laudo(
        resultado, depois, exames_brnet, payload.get("cnpj_processado"), run_id, contar_nas_metricas=False
    )
    analise = workflow_service.detalhar_analise(
        resultado, depois, exames_ocr, exames_brnet, nome, cpf, run_id, regras, contar_nas_metricas=False
    )
    if "monitoramento" in detalhes:  # mede o envio, não a edição
        analise["analysis_details"]["monitoramento"] = detalhes["monitoramento"]
    comparativo = resultado["exames_comparativo"]
    editado.update(
        exames_ocr=exames_ocr,
        tabela_comparacao=comparativo,
        analise_comparacao=resultado["mensagem"],
        analysis_details=analise["analysis_details"],
        confidence_score=analise["confidence_score"],
        confidence_details=analise["confidence_details"],
    )
    validacao.update(
        exames_faltantes=[i["exame"] for i in comparativo if i.get("status") == "faltante"]
        + ([workflow_service.KIT_VIX_FALTANTE] if regras["falta_kit_vix"] else []),
        exames_extras=[i["exame"] for i in comparativo if i.get("status") == "extra_no_ocr"],
        outra_pessoa=analise["rejeitado_por_outra_pessoa"],
        data_antiga=regras["rejeitado_por_data"],
        sinais_vitais=regras["sinais_impossiveis"],
        analysis=resultado["mensagem"],
    )
    if payload.get("status") != "error":
        editado["decisao_final"] = resultado["mensagem"]
    return editado


def editar(payload: dict, markdown: str, layout: Optional[dict], conteudo: bytes, ordem: list[int], run_id: str) -> Edicao:
    """
    O documento com as páginas na `ordem`: o número atual de cada página que fica, na posição nova. A página que não
    está na `ordem` sai. `conteudo` é o arquivo guardado, lido só para saber se o PDF editado pode ser montado. Não grava
    nada.
    """
    divisao = reordenacao_paginas._dividir(markdown)
    if divisao is None:
        raise EdicaoImpossivel("A leitura deste documento não separa as páginas, e ele não pode ser editado.")
    total = len(divisao[1])
    if not ordem:
        raise EdicaoInvalida("O documento precisa ficar com pelo menos uma página.")
    if len(set(ordem)) != len(ordem) or not set(ordem) <= set(range(1, total + 1)):
        raise EdicaoInvalida("A ordem enviada não corresponde às páginas do documento.")
    if ordem == list(range(1, total + 1)):
        raise EdicaoInvalida("Nenhuma página mudou.")

    reordenacao = payload.get("reordenacao_paginas")
    try:
        atual = ordem_no_arquivo(payload)
        if atual is None and isinstance(reordenacao, dict) and reordenacao.get("reordenar_na_leitura"):
            # O envio não conseguiu regravar o arquivo: ele ainda está na ordem em que chegou.
            atual = reordenacao["ordem"]
        no_disco = reordenacao_paginas.contar_paginas(conteudo)
        if (len(atual) if atual else no_disco) != total:
            raise EdicaoImpossivel("O PDF e a leitura têm números de página diferentes, e ele não pode ser editado.")
        atual = atual or list(range(1, total + 1))
        no_arquivo = [atual[n - 1] for n in ordem]
        reordenacao_paginas.reordenar_pdf(conteudo, no_arquivo, parcial=True)
    except EdicaoImpossivel:
        raise
    except Exception as erro:
        raise EdicaoImpossivel("Este PDF não pode ser regravado.") from erro

    tipos = tipos_das_paginas(payload, markdown)
    excluidas = [{"pagina": n, "tipo": tipos[n - 1]} for n in range(1, total + 1) if n not in set(ordem)]
    novo_markdown = reordenacao_paginas.renumerar_markdown(markdown, ordem, parcial=True)
    if excluidas:
        editado = _reanalisar(payload, markdown, novo_markdown, ordem, run_id)
    else:
        editado = _so_a_ordem(payload, ordem)

    editado["ocr_result"] = {
        **(editado.get("ocr_result") or {}),
        "text": novo_markdown,
        **({"exames_extraidos": editado.get("exames_ocr") or []} if excluidas else {}),
    }
    if isinstance(reordenacao, dict) and reordenacao.get("ordem"):
        # Continua apontando para a página em que cada uma chegou, sem as excluídas.
        chegada = [reordenacao["ordem"][n - 1] for n in ordem]
        editado["reordenacao_paginas"] = {
            **{k: v for k, v in reordenacao.items() if k != "reordenar_na_leitura"},
            "ordem": chegada,
            "alterada": chegada != list(range(1, len(reordenacao["ordem"]) + 1)),
            "arquivo_reordenado": True,
        }
    anterior = payload.get("edicao_paginas") or {}
    editado["edicao_paginas"] = {
        "versao": versao(payload) + 1,
        "paginas_excluidas": int(anterior.get("paginas_excluidas") or 0) + len(excluidas),
        "ordem": no_arquivo,
    }

    encontrados = {i["exame"] for i in _comparativo(editado) if i.get("status") == "encontrado"}
    return Edicao(
        markdown=novo_markdown,
        layout=_layout_editado(layout, ordem),
        payload=editado,
        exames_ocr=editado.get("exames_ocr") or [],
        excluidas=excluidas,
        exames_sem_laudo=[
            i["exame"] for i in _comparativo(payload) if i.get("status") == "encontrado" and i["exame"] not in encontrados
        ],
        paginas_antes=total,
    )
