"""
Edição das páginas do PDF na Checagem (STC-1411).

- `GET /documents/{id}/paginas`: o que a tela de edição mostra (tipo de cada página, exames com o laudo nela, se o
  documento pode ser editado) e o log das edições.
- `PUT /documents/{id}/paginas`: aplica a ordem nova, com ou sem páginas excluídas. O texto do OCR, a posição das linhas
  e a análise mudam juntos (`app/services/edicao_paginas.py`).

Só Administrador, Gestor e Checador, e só antes da decisão do revisor. O arquivo guardado não muda: continua o reordenado
no envio, completo, e o PDF editado é montado por `GET /documents/{id}/view`.
"""
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth import require_checker
from app.core.database import user_db
from app.models.paginas import EdicaoPedida, EdicaoSalva, PaginasDocumento
from app.models.user import User
from app.services import arquivo_documento, edicao_paginas, workflow_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["Páginas do documento"])

_CONFLITO = "O documento mudou enquanto você editava. Abra a edição de novo."


def _documento(document_id: str):
    document = user_db.get_document_by_id(document_id)
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Documento não encontrado")
    return document


def _payload(document) -> dict:
    return document.result_payload if isinstance(document.result_payload, dict) else {}


@router.get("/{document_id}/paginas", response_model=PaginasDocumento)
def paginas_do_documento(document_id: str, current_user: User = Depends(require_checker)) -> PaginasDocumento:
    document = _documento(document_id)
    payload, markdown = _payload(document), document.ocr_markdown or ""
    try:
        exames = edicao_paginas.exames_por_pagina(payload, markdown)
    except Exception as erro:  # noqa: BLE001 — só o aviso da tela depende disto
        logger.warning("[PAGINAS] Exames por página de %s não lidos: %s", document_id, type(erro).__name__)
        exames = {}
    return PaginasDocumento(
        bloqueio=edicao_paginas.bloqueio(document),
        versao=edicao_paginas.versao(payload),
        tipos=edicao_paginas.tipos_das_paginas(payload, markdown),
        exames_por_pagina=exames,
        historico=user_db.edicoes_paginas(document_id),
    )


@router.put("/{document_id}/paginas", response_model=EdicaoSalva)
def editar_paginas(
    document_id: str,
    pedido: EdicaoPedida,
    request: Request,
    current_user: User = Depends(require_checker),
) -> EdicaoSalva:
    document = _documento(document_id)
    payload = _payload(document)
    motivo = edicao_paginas.bloqueio(document)
    if motivo:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=motivo)
    if pedido.versao != edicao_paginas.versao(payload):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_CONFLITO)
    caminho = arquivo_documento.localizar(document)
    if not caminho:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Arquivo do documento não encontrado")

    try:
        edicao = edicao_paginas.editar(
            payload,
            document.ocr_markdown or "",
            user_db.get_document_layout(document_id),
            Path(caminho).read_bytes(),
            pedido.ordem,
            run_id=document.run_id or document_id,
        )
    except edicao_paginas.EdicaoInvalida as erro:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(erro))
    except edicao_paginas.EdicaoImpossivel as erro:
        logger.warning("[PAGINAS] Documento %s não editável: %s", document_id, type(erro.__cause__ or erro).__name__)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(erro))

    status_depois = workflow_service.decisao_da_ia(edicao.payload)
    versao = edicao_paginas.versao(edicao.payload)
    # A edição muda o `updated_at`, que a tela mostra como "Data de Processamento": guarda a de antes da 1ª edição.
    processado_em = (payload.get("edicao_paginas") or {}).get("processado_em") or (
        document.updated_at.isoformat() if document.updated_at else None
    )
    edicao.payload["edicao_paginas"]["processado_em"] = processado_em
    gravado = user_db.gravar_edicao_paginas(
        document_id,
        lido_em=document.updated_at,
        ocr_markdown=edicao.markdown,
        result_payload=edicao.payload,
        validation_status=status_depois,
        exams_ocr=edicao.exames_ocr,
        layout=edicao.layout,
        edicao={
            "versao": versao,
            "paginas_antes": edicao.paginas_antes,
            "ordem": pedido.ordem,
            "excluidas": edicao.excluidas,
            "exames_sem_laudo": edicao.exames_sem_laudo,
            "status_antes": document.validation_status,
            "status_depois": status_depois,
            "editado_por_id": current_user.id,
            "editado_por_email": current_user.email,
        },
    )
    if gravado is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_CONFLITO)
    # Só números de página, tipo e nome de exame: nada do paciente.
    request.state.audit = {
        "action": "documents.paginas.editadas",
        "resource": "documents",
        "resource_id": document_id,
        "metadata": {
            "versao": versao,
            "paginas_antes": edicao.paginas_antes,
            "ordem": pedido.ordem,
            "excluidas": edicao.excluidas,
            "exames_sem_laudo": edicao.exames_sem_laudo,
            "status_antes": document.validation_status,
            "status_depois": status_depois,
        },
    }
    logger.info(
        "[PAGINAS] Documento %s editado (versão %d): %d página(s) antes, %d excluída(s), %d exame(s) sem laudo",
        document_id, versao, edicao.paginas_antes, len(edicao.excluidas), len(edicao.exames_sem_laudo),
    )
    # A tela não usa o texto do OCR: ele fica fora da resposta, como na lista.
    resposta = {**edicao.payload, "ocr_result": {**edicao.payload["ocr_result"], "text": None}}
    return EdicaoSalva(
        documento=gravado.model_copy(update={"ocr_markdown": None, "result_payload": resposta}),
        exames_sem_laudo=edicao.exames_sem_laudo,
        status_antes=document.validation_status,
        status_depois=status_depois,
    )
