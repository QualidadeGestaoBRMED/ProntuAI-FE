"""
Refaz o PDF de um documento como era antes de o revisor editar as páginas (STC-1411).

Junta o PDF atual com as páginas excluídas que ficaram guardadas, da última edição para a primeira. Só lê: o documento
continua como está, e o resultado vai para `--saida`. As páginas são as mesmas, na mesma ordem; o arquivo não é idêntico
byte a byte ao que existia.

    PYTHONPATH=. DATABASE_URL=... python scripts/remontar_documento_editado.py <document_id> --saida /tmp/antes.pdf

Documento arquivado: baixe do Drive o PDF e os `excluidas_<document_id>_*.pdf` e passe a pasta em `--pasta`.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

from app.services import paginas_excluidas


def _ler(caminho: str, pasta: str | None) -> bytes:
    arquivo = Path(pasta) / Path(caminho).name if pasta else Path(caminho)
    if not arquivo.is_file():
        sys.exit(f"Arquivo não encontrado: {arquivo}")
    return arquivo.read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("document_id")
    parser.add_argument("--saida", required=True)
    parser.add_argument("--versao", type=int, default=0, help="como ficou depois desta edição (0 = antes de todas)")
    parser.add_argument("--pasta", help="onde estão os PDFs, quando não estão no caminho gravado no banco")
    args = parser.parse_args()
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL não definida.")
    if os.path.exists(args.saida):
        sys.exit(f"{args.saida} já existe.")

    with create_engine(url).connect() as conexao:
        conexao.execute(text("SET TRANSACTION READ ONLY"))
        arquivo = conexao.execute(text("SELECT file_path FROM documents WHERE id = :id"), {"id": args.document_id}).scalar()
        edicoes = conexao.execute(
            text("SELECT versao, ordem, excluidas, arquivo_excluidas FROM documento_edicoes_paginas "
                 "WHERE document_id = :id AND versao > :versao ORDER BY versao DESC"),
            {"id": args.document_id, "versao": args.versao},
        ).all()
    if not arquivo or not edicoes:
        sys.exit("Documento inexistente ou sem edição depois da versão pedida.")

    conteudo = _ler(arquivo, args.pasta)
    for versao, ordem, excluidas, guardado in edicoes:
        try:
            conteudo = paginas_excluidas.remontar(
                conteudo, ordem, _ler(guardado, args.pasta) if guardado else None, excluidas
            )
        except ValueError as erro:
            sys.exit(f"Edição {versao}: {erro}.")
    Path(args.saida).write_bytes(conteudo)
    print(f"{args.saida}: {len(edicoes)} edição(ões) desfeita(s).")


if __name__ == "__main__":
    main()
