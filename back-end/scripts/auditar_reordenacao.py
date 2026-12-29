#!/usr/bin/env python3
"""
Auditoria da reordenação de páginas (`app/services/reordenacao_paginas.py`):
quantos documentos passaram, quantos têm sinal de ordem possivelmente errada,
em que página e onde se corrige.

Uso (produção, de fora: `ops/reordenacao/auditar_producao.sh` faz tudo e traz
os arquivos):
  docker exec prontuai-backend python scripts/auditar_reordenacao.py --desde 2026-12-28
Local, contra uma cópia do banco:
  cd back-end
  DATABASE_URL=postgresql://... .venv/bin/python scripts/auditar_reordenacao.py --desde 2026-12-01 --simular

O que faz, por documento: volta o markdown gravado para a ordem em que a
clínica mandou (pelo `ordem` gravado) e roda o classificador ATUAL deste código
por cima. Então os sinais e a ordem são os da regra que está no repositório —
corrigiu o classificador, rode de novo contra o mesmo período e veja os sinais
caírem e quantos documentos "mudariam" de ordem, antes de subir.

  padrão      só os documentos que a produção reordenou (têm `reordenacao_paginas`)
  --simular   todo documento com OCR no período, inclusive os que nunca foram
              reordenados (o markdown deles já está na ordem de chegada): mede
              a regra antes de ligar ou sobre um período antigo

Saída em `--saida` (padrão /tmp/auditoria_reordenacao):
  resumo.txt            o mesmo resumo do terminal
  documentos.csv        um por documento: páginas, se a ordem mudou, sinais, regravação
  casos.csv             um por página com sinal: tipo, vizinhas, título, onde corrigir
  titulos_sem_tipo.csv  os títulos que o classificador não reconheceu, do mais frequente

**Somente leitura**, e sem `user_db`: não importa o app, não roda DDL, não
chama OpenAI nem OCR. Lê em lotes, cada um numa transação READ ONLY fechada
logo depois. Nome do paciente não sai: o título leva `***` no lugar dos nomes
do `patient_name`, em duas ou mais palavras seguidas do vocabulário de nomes
(o mesmo de `nomes_conhecidos`) e no nome de médico, e passa por `pii.redigir`.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text  # noqa: E402

from app.core.pii import redigir  # noqa: E402
from app.services import reordenacao_paginas as rp  # noqa: E402

LOTE = 100

SQL_IDS = """
SELECT d.id FROM documents d
WHERE d.ocr_markdown IS NOT NULL
  AND d.created_at >= CAST(:desde AS date) AND d.created_at < CAST(:ate AS date) + 1
  {filtro}
ORDER BY d.created_at
"""
FILTRO_REORDENADOS = "AND jsonb_typeof(CAST(d.result_payload AS jsonb) -> 'reordenacao_paginas') = 'object'"
SQL_LOTE = """
SELECT d.id, d.created_at, COALESCE(c.name, ''), COALESCE(d.patient_name, ''), d.ocr_markdown,
       CAST(CAST(d.result_payload AS jsonb) -> 'reordenacao_paginas' AS text),
       CAST(d.result_payload AS jsonb) -> 'edicao_paginas' IS NOT NULL
FROM documents d LEFT JOIN clinics c ON c.id = d.clinic_id
WHERE d.id = ANY(:ids)
ORDER BY d.created_at
"""

# Mesmo vocabulário de `nomes_conhecidos` (palavra de nome em 3+ pacientes, por CPF), lido aqui sem o app.
SQL_NOMES = "SELECT MIN(patient_name) FROM documents WHERE patient_name IS NOT NULL AND cpf IS NOT NULL GROUP BY cpf"
MINIMO_PACIENTES = 3
_PARTICULAS = {"DA", "DE", "DO", "DAS", "DOS", "E", "DI", "DU"}

_RE_MARCAS = re.compile(r"[#*|_>`]+")
_RE_ESPACOS = re.compile(r"\s+")
# Nome de médico no cabeçalho do laudo ("DR CARLOS ... OFTALMOLOGIA"): fica só o título.
_RE_MEDICO = re.compile(r"\b(DRA?|DOUTORA?)\b\.?(\s+[^\W\d_]+)+", re.IGNORECASE)


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


# Linha de cabeçalho que não diz o que a página é: a marca da rede e o portal.
_PALAVRAS_DE_CABECALHO = {"BR", "MED", "BRMED", "BRNET", "GRUPO", "CLINICA", "LTDA", "DA", "DE", "DO", "DAS", "DOS", "E"}


def _palavras(texto: str) -> set[str]:
    return {_sem_acento(t).upper() for t in re.findall(r"[^\W\d_]+", texto or "")}


def vocabulario_de_nomes(nomes: list[str]) -> frozenset[str]:
    contagem: Counter = Counter()
    for nome in nomes:
        contagem.update({t for t in _palavras(nome) if len(t) > 1 and t not in _PARTICULAS})
    return frozenset(t for t, n in contagem.items() if n >= MINIMO_PACIENTES)


def _mascarar_nomes(palavras: list[str], normalizadas: list[str], vocabulario: frozenset[str]) -> list[str]:
    """Duas ou mais palavras de nome seguidas (partícula no meio vale) viram `***`; palavra isolada fica:
    `ROSA` sozinha apagaria `ROSA DE BENGALA`."""
    saida = list(palavras)
    i = 0
    while i < len(palavras):
        j, nomes = i, 0
        while j < len(palavras) and (normalizadas[j] in vocabulario or (nomes and normalizadas[j] in _PARTICULAS)):
            nomes += normalizadas[j] in vocabulario
            j += 1
        if nomes >= 2:
            saida[i:j] = ["***"] * (j - i)
            i = j
        else:
            i += 1
    return saida


def titulo_da_pagina(texto: str, nome_paciente: str = "", clinica: str = "",
                     vocabulario: frozenset[str] = frozenset()) -> str:
    """
    As duas primeiras linhas do topo com cara de título (sem rótulo "Campo:", com
    letras), pulando a do nome do paciente e a da marca da clínica ou da rede. O
    que sobra do nome sai como `***`. É a pista para a regra que faltou em TIPOS.
    """
    tokens_nome = {t for t in _palavras(nome_paciente) if len(t) >= 3}
    ignorar = _palavras(clinica) | _PALAVRAS_DE_CABECALHO
    achadas: list[str] = []
    for linha in rp._topo(texto).splitlines():
        linha = _RE_ESPACOS.sub(" ", _RE_MARCAS.sub(" ", linha)).strip(" -.,;")
        letras = sum(c.isalpha() for c in linha)
        if ":" in linha or letras < 4 or letras < len(linha) / 2:
            continue
        palavras = linha.split(" ")
        normalizadas = [_sem_acento(p).upper().strip(".,;()") for p in palavras]
        if all(n in tokens_nome or n in ignorar or not n.isalpha() for n in normalizadas):
            continue  # só nome do paciente, marca ou número
        palavras = [("***" if n in tokens_nome else p) for p, n in zip(palavras, normalizadas)]
        palavras = _mascarar_nomes(palavras, normalizadas, vocabulario)
        achadas.append(_RE_MEDICO.sub(r"\1 ***", " ".join(palavras)))
        if len(achadas) == 2:
            break
    return redigir(" / ".join(achadas))[:100].upper()


def _chegada(markdown: str, reordenacao: dict | None) -> str:
    """O markdown na ordem em que a clínica mandou."""
    if not reordenacao or not reordenacao.get("alterada"):
        return markdown
    ordem = reordenacao["ordem"]
    volta = [ordem.index(n) + 1 for n in range(1, len(ordem) + 1)]
    return rp.renumerar_markdown(markdown, volta)


def auditar_documento(markdown: str, reordenacao: dict | None, nome_paciente: str = "", clinica: str = "",
                      vocabulario: frozenset[str] = frozenset()) -> dict | None:
    """Classificação atual sobre a ordem de chegada. None quando o markdown não tem páginas marcadas."""
    try:
        chegada = _chegada(markdown, reordenacao)
    except (ValueError, KeyError, TypeError):
        return None
    divisao = rp._dividir(chegada)
    if divisao is None:
        return None
    _, trechos = divisao
    paginas = [rp._texto_e_palavras(trechos[n]) for n in range(1, len(trechos) + 1)]
    numeracoes = [rp.numeracao_impressa(t) for t, _ in paginas]
    tipos = rp.classificar_paginas(paginas, numeracoes)
    ordem = rp.ordem_por_tipo(tipos, numeracoes)
    gravada = (reordenacao or {}).get("ordem") or list(range(1, len(tipos) + 1))
    return {
        "paginas": len(tipos),
        "tipos": tipos,
        "ordem": ordem,
        "alterada": ordem != list(range(1, len(tipos) + 1)),
        "mudaria": reordenacao is not None and ordem != gravada,
        "sinais": rp.diagnosticar(paginas, tipos, ordem),
        "titulos": {n: titulo_da_pagina(paginas[n - 1][0], nome_paciente, clinica, vocabulario)
                    for n in range(1, len(tipos) + 1)},
    }


def _regravacao(reordenacao: dict | None) -> str:
    if not reordenacao or not reordenacao.get("alterada"):
        return ""
    if reordenacao.get("reordenar_na_leitura"):
        return "na_leitura"
    return "falhou" if reordenacao.get("arquivo_reordenado") is False else "ok"


def _pct(parte: int, todo: int) -> str:
    return f"{100 * parte / todo:5.1f}%" if todo else "    -"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--desde", metavar="AAAA-MM-DD", default=str(date.today() - timedelta(days=7)))
    parser.add_argument("--ate", metavar="AAAA-MM-DD", default=str(date.today()), help="inclusive")
    parser.add_argument("--simular", action="store_true", help="todo documento com OCR, não só os reordenados")
    parser.add_argument("--saida", default="/tmp/auditoria_reordenacao")
    parser.add_argument("--titulos", type=int, default=25, help="quantos títulos sem tipo mostrar no resumo")
    args = parser.parse_args()

    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL não definida", file=sys.stderr)
        return 2
    engine = create_engine(url, pool_pre_ping=True)
    filtros = {"desde": args.desde, "ate": args.ate}

    def _ler(sql: str, parametros: dict) -> list:
        with engine.connect() as conexao:
            conexao.execute(text("SET TRANSACTION READ ONLY"))
            linhas = conexao.execute(text(sql), parametros).fetchall()
            conexao.rollback()
        return linhas

    vocabulario = vocabulario_de_nomes([linha[0] for linha in _ler(SQL_NOMES, {})])
    ids = [linha[0] for linha in _ler(SQL_IDS.format(filtro="" if args.simular else FILTRO_REORDENADOS), filtros)]

    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    cont: Counter = Counter()
    docs_por_sinal: Counter = Counter()
    paginas_por_sinal: Counter = Counter()
    paginas_por_tipo: Counter = Counter()
    regravacao: Counter = Counter()
    versoes: Counter = Counter()
    titulos: dict[str, list] = defaultdict(lambda: [0, set(), ""])

    with open(saida / "documentos.csv", "w", newline="", encoding="utf-8") as f_docs, \
            open(saida / "casos.csv", "w", newline="", encoding="utf-8") as f_casos:
        docs = csv.writer(f_docs)
        casos = csv.writer(f_casos)
        docs.writerow(["document_id", "criado_em", "clinica", "paginas", "versao_gravada", "ordem_alterada",
                       "mudaria_com_codigo_atual", "regravacao", "sinais"])
        casos.writerow(["document_id", "criado_em", "clinica", "sinal", "pagina_chegada", "pagina_nova", "tipo",
                        "tipo_antes", "tipo_depois", "titulo", "onde_corrigir"])
        for inicio in range(0, len(ids), LOTE):
            for id_, criado, clinica, nome, markdown, reord_json, editado in _ler(SQL_LOTE, {"ids": ids[inicio:inicio + LOTE]}):
                # Páginas editadas pelo revisor (STC-1411): a ordem é dele, e a de chegada não se refaz com exclusão.
                if editado:
                    cont["editados_pelo_revisor"] += 1
                    continue
                reordenacao = json.loads(reord_json) if reord_json and reord_json != "null" else None
                auditoria = auditar_documento(markdown or "", reordenacao, nome, clinica, vocabulario)
                if auditoria is None:
                    cont["sem_paginas_marcadas"] += 1
                    continue
                cont["documentos"] += 1
                cont["paginas"] += auditoria["paginas"]
                cont["alterada"] += auditoria["alterada"]
                cont["mudaria"] += auditoria["mudaria"]
                versoes[str((reordenacao or {}).get("versao", "nunca reordenado"))] += 1
                estado = _regravacao(reordenacao)
                if estado:
                    regravacao[estado] += 1
                paginas_por_tipo.update(auditoria["tipos"])
                sinais = auditoria["sinais"]
                cont["com_sinal"] += bool(sinais)
                docs.writerow([id_, criado.date(), clinica, auditoria["paginas"], (reordenacao or {}).get("versao", ""),
                               int(auditoria["alterada"]), int(auditoria["mudaria"]), estado, " ".join(sinais)])
                nova = {original: i for i, original in enumerate(auditoria["ordem"], start=1)}
                tipos = auditoria["tipos"]
                for sinal, paginas in sinais.items():
                    docs_por_sinal[sinal] += 1
                    paginas_por_sinal[sinal] += len(paginas) or 1
                    for n in paginas or [0]:
                        titulo = auditoria["titulos"].get(n, "")
                        casos.writerow([
                            id_, criado.date(), clinica, sinal, n or "", nova.get(n, ""), tipos[n - 1] if n else "",
                            tipos[n - 2] if n > 1 else "", tipos[n] if n and n < len(tipos) else "", titulo,
                            rp.ONDE_CORRIGIR[sinal],
                        ])
                        if sinal == "sem_tipo" and titulo:
                            item = titulos[titulo]
                            item[0] += 1
                            item[1].add(id_)
                            item[2] = item[2] or id_

    ranking = sorted(titulos.items(), key=lambda kv: (-kv[1][0], kv[0]))
    with open(saida / "titulos_sem_tipo.csv", "w", newline="", encoding="utf-8") as f:
        escritor = csv.writer(f)
        escritor.writerow(["titulo", "paginas", "documentos", "exemplo_document_id"])
        for titulo, (paginas, documentos, exemplo) in ranking:
            escritor.writerow([titulo, paginas, len(documentos), exemplo])

    total = cont["documentos"]
    linhas = [
        f"Reordenação de páginas — {args.desde} a {args.ate} — "
        f"{'todos os documentos com OCR (--simular)' if args.simular else 'documentos reordenados pela produção'}",
        f"classificador do código: VERSAO {rp.VERSAO}",
        "",
        f"documentos           {total:6d}   ({cont['paginas']} páginas; {cont['sem_paginas_marcadas']} sem marcação de página e "
        f"{cont['editados_pelo_revisor']} com páginas editadas pelo revisor, fora)",
        f"ordem alterada       {cont['alterada']:6d}   {_pct(cont['alterada'], total)}   (pela regra deste código)",
        f"com algum sinal      {cont['com_sinal']:6d}   {_pct(cont['com_sinal'], total)}",
    ]
    if not args.simular:
        linhas.append(f"mudaria c/ o código  {cont['mudaria']:6d}   {_pct(cont['mudaria'], total)}   "
                      "(ordem gravada ≠ a que este código daria)")
    if regravacao:
        linhas.append("regravação do PDF    " + "  ".join(f"{k}: {v}" for k, v in sorted(regravacao.items())))
    linhas.append("versão gravada       " + "  ".join(f"{k}: {v}" for k, v in sorted(versoes.items())))
    linhas += ["", "sinal                          docs      %   páginas   onde corrigir (reordenacao_paginas.py)"]
    for sinal in rp.SINAIS:
        linhas.append(f"{sinal:28} {docs_por_sinal[sinal]:6d} {_pct(docs_por_sinal[sinal], total)} "
                      f"{paginas_por_sinal[sinal]:8d}   {rp.ONDE_CORRIGIR[sinal]}")
    linhas += ["", "páginas por tipo: " + ", ".join(f"{t} {q}" for t, q in paginas_por_tipo.most_common())]
    linhas += ["", f"títulos sem tipo mais frequentes (de {len(ranking)}; lista inteira em titulos_sem_tipo.csv):"]
    for titulo, (paginas, documentos, exemplo) in ranking[:args.titulos]:
        linhas.append(f"  {paginas:5d} pág. {len(documentos):5d} docs  {titulo}   ex.: {exemplo}")
    linhas += ["", f"arquivos em {saida}: resumo.txt, documentos.csv, casos.csv, titulos_sem_tipo.csv"]

    resumo = "\n".join(linhas)
    (saida / "resumo.txt").write_text(resumo + "\n", encoding="utf-8")
    print(resumo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
