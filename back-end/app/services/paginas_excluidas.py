"""
As páginas que o revisor excluiu do PDF (STC-1411): o que fica guardado delas e como refazer o documento de antes.

O PDF de antes da edição não fica guardado inteiro (decisão de 29/12/2026): ele é o editado mais as páginas que saíram.
Guardar só elas ocupa uns 17% do que ocuparia a cópia (medido em 156 PDFs reais), e mudar só a ordem não guarda nada. A
ordem anterior está no log (`documento_edicoes_paginas`).

Como o PDF anterior é apagado, `conferir` compara antes, página a página, o que ele tinha com o que ficou guardado.
"""
from __future__ import annotations

import hashlib
import io
from typing import Any, Optional

from app.services import reordenacao_paginas


def _somar(objeto: Any, soma: Any, vistos: set[int]) -> None:
    """Soma no hash as chaves, os nomes, os números e os dados (texto da página, imagens, fontes), sem a numeração dos
    objetos, que muda quando o PDF é regravado."""
    from PyPDF2.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject

    objeto = objeto.get_object() if hasattr(objeto, "get_object") else objeto
    if isinstance(objeto, (DictionaryObject, ArrayObject)):
        if id(objeto) in vistos:
            return
        vistos.add(id(objeto))
    if isinstance(objeto, DictionaryObject):
        for chave in sorted(objeto.keys()):
            # `/Length` é regravado; `/Parent` volta para o documento inteiro.
            if chave in ("/Length", "/Parent"):
                continue
            soma.update(str(chave).encode("utf-8", "surrogatepass"))
            _somar(objeto.raw_get(chave), soma, vistos)
        if isinstance(objeto, StreamObject):
            dados = objeto._data
            soma.update(dados if isinstance(dados, bytes) else str(dados).encode("latin-1", "replace"))
    elif isinstance(objeto, ArrayObject):
        for item in objeto:
            _somar(item, soma, vistos)
    elif isinstance(objeto, (FloatObject, NumberObject)):
        soma.update(f"{float(objeto):.3f};".encode())
    elif isinstance(objeto, NameObject):
        soma.update(str(objeto).encode("utf-8", "surrogatepass"))


def impressoes(conteudo: bytes) -> list[str]:
    """O SHA-256 do que cada página mostra, na ordem do PDF. Não muda quando a página vai para outro arquivo."""
    from PyPDF2 import PdfReader
    from PyPDF2.generic import NameObject

    saida = []
    for pagina in PdfReader(io.BytesIO(conteudo)).pages:
        soma = hashlib.sha256()
        vistos: set[int] = set()
        for chave in ("/MediaBox", "/Rotate", "/Contents", "/Resources"):
            if NameObject(chave) in pagina:
                soma.update(chave.encode())
                _somar(pagina.raw_get(chave), soma, vistos)
        saida.append(soma.hexdigest())
    return saida


def separar(conteudo: bytes, paginas: list[int]) -> Optional[bytes]:
    """Um PDF só com as `paginas` (números de antes da edição, em ordem crescente). None quando nenhuma saiu."""
    return reordenacao_paginas.reordenar_pdf(conteudo, sorted(paginas), parcial=True) if paginas else None


def conferir(antes: bytes, editado: bytes, ordem: list[int], excluidas: Optional[bytes], paginas: list[int]) -> list[str]:
    """O hash de cada página excluída. ValueError quando alguma página de antes não ficou igual em nenhum dos dois PDFs."""
    original = impressoes(antes)
    if impressoes(editado) != [original[n - 1] for n in ordem]:
        raise ValueError("página do PDF editado diferente da de antes")
    guardadas = impressoes(excluidas) if excluidas else []
    if guardadas != [original[n - 1] for n in sorted(paginas)]:
        raise ValueError("página excluída diferente da de antes")
    return guardadas


def remontar(editado: bytes, ordem: list[int], guardadas: Optional[bytes], excluidas: list[dict]) -> bytes:
    """
    O PDF de antes da edição: as páginas do `editado` e as `guardadas`, cada uma no número que tinha. `ordem` e
    `excluidas` são os da linha do log. ValueError quando o arquivo não é o daquela edição.
    """
    from PyPDF2 import PdfReader, PdfWriter

    ficaram = PdfReader(io.BytesIO(editado)).pages
    sairam = PdfReader(io.BytesIO(guardadas)).pages if guardadas else []
    excluidas = sorted(excluidas, key=lambda p: p["pagina"])
    if len(ficaram) != len(ordem) or len(sairam) != len(excluidas):
        raise ValueError("número de páginas diferente do que está no log")
    for pagina, impressao in zip(excluidas, impressoes(guardadas) if guardadas else []):
        if pagina.get("sha256") and pagina["sha256"] != impressao:
            raise ValueError(f"a página {pagina['pagina']} guardada não é a que foi excluída")
    lugar = {n: ficaram[i] for i, n in enumerate(ordem)}
    lugar.update({p["pagina"]: sairam[i] for i, p in enumerate(excluidas)})
    escritor = PdfWriter()
    for numero in sorted(lugar):
        escritor.add_page(lugar[numero])
    saida = io.BytesIO()
    escritor.write(saida)
    return saida.getvalue()
