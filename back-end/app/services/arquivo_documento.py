"""Onde está, no disco, o PDF de um documento."""
from __future__ import annotations

import os
import re
from typing import Any, Optional

from app.core.config import settings


def _nome_seguro(filename: Optional[str]) -> str:
    base = os.path.basename(filename or "documento")
    return re.sub(r"[^A-Za-z0-9._-]", "_", base) or "documento"


def localizar(document: Any) -> Optional[str]:
    """O caminho do arquivo guardado, sempre dentro de `DOCUMENT_STORAGE_DIR`. None quando ele não está no disco
    (arquivado no Drive ou perdido)."""
    base_dir = os.path.abspath(settings.DOCUMENT_STORAGE_DIR)
    base_dir_prefix = base_dir + os.sep
    candidate_paths: list[str] = []
    file_path = getattr(document, "file_path", None)

    def add_candidate(path: Optional[str]) -> None:
        if path and path not in candidate_paths:
            candidate_paths.append(path)

    add_candidate(file_path)
    # Se vier path relativo, resolve dentro do diretório de uploads
    if file_path and not os.path.isabs(file_path):
        add_candidate(os.path.join(base_dir, file_path))
    # Fallback para paths absolutos antigos: tenta basename no diretório atual
    if file_path:
        add_candidate(os.path.join(base_dir, os.path.basename(file_path)))

    # Fallback por NOME do arquivo, só para registros antigos sem file_path
    # persistido. O `if not file_path` não é detalhe: o casamento por sufixo
    # abaixo aceita qualquer "<prefixo>_<nome_sanitizado>", e nomes originais
    # repetem muito neste domínio (exame.pdf, resultado.pdf). Com file_path
    # gravado e o arquivo ausente — o que passou a ser comum depois do
    # arquivamento no Drive — este fallback encontraria o arquivo de OUTRO
    # paciente com o mesmo nome original e o serviria como se fosse deste
    # documento; pior, quem chama gravaria esse caminho errado no
    # file_path, tornando a troca permanente. Quando há file_path, arquivo
    # ausente tem de virar 404/410, nunca o PDF de outra pessoa.
    if not file_path:
        original_safe_name = _nome_seguro(document.filename)
        add_candidate(os.path.join(base_dir, original_safe_name))
        try:
            for entry in os.scandir(base_dir):
                if not entry.is_file():
                    continue
                if entry.name == original_safe_name or entry.name.endswith(f"_{original_safe_name}"):
                    add_candidate(entry.path)
        except FileNotFoundError:
            pass

    for candidate in candidate_paths:
        abs_candidate = os.path.abspath(candidate)
        if abs_candidate.startswith(base_dir_prefix) and os.path.exists(abs_candidate):
            return abs_candidate
    return None
