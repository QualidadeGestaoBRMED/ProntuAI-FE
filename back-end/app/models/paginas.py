"""Edição das páginas do PDF na Checagem (STC-1411): o que a tela mostra, o que ela manda e o log."""
from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.document import Document


class PaginaExcluida(BaseModel):
    # Número que a página tinha antes da edição.
    pagina: int
    tipo: str


class EdicaoRegistrada(BaseModel):
    """Uma linha do log."""
    versao: int
    paginas_antes: int
    # Número que cada página tinha antes da edição, na ordem nova.
    ordem: List[int]
    excluidas: List[PaginaExcluida]
    exames_sem_laudo: List[str]
    status_antes: Optional[str] = None
    status_depois: Optional[str] = None
    editado_por_email: Optional[str] = None
    editado_em: datetime


class PaginasDocumento(BaseModel):
    # Por que o documento não pode ser editado; None = pode.
    bloqueio: Optional[str] = None
    versao: int = 0
    # Tipo de cada página, na ordem atual.
    tipos: List[str] = []
    # Exames encontrados cujo laudo começa em cada página.
    exames_por_pagina: Dict[int, List[str]] = {}
    # Da mais nova para a mais antiga.
    historico: List[EdicaoRegistrada] = []


class EdicaoPedida(BaseModel):
    # O número atual de cada página que fica, na posição nova. A que não vier é excluída.
    ordem: List[int] = Field(..., min_length=1, max_length=2000)
    # A `versao` que a tela leu: o documento pode ter sido editado por outra pessoa enquanto isso.
    versao: int = Field(0, ge=0)


class EdicaoSalva(BaseModel):
    documento: Document
    exames_sem_laudo: List[str]
    status_antes: Optional[str] = None
    status_depois: Optional[str] = None
