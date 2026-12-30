"""
Edição das páginas do PDF pelo revisor (STC-1411): o arquivo, o texto, as posições e a análise mudam juntos; o exame
cujo laudo saiu deixa de ser encontrado; só quem decide na Checagem edita, e só antes da decisão.

O PDF tem páginas em branco de larguras diferentes, para saber qual página foi parar onde.

    PYTHONPATH=back-end pytest back-end/tests/test_edicao_paginas.py -q --noconftest
"""
from __future__ import annotations

import asyncio
import importlib
import io
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PyPDF2 import PdfReader, PdfWriter

from app.models.document import Document
from app.models.user import User, UserRole
from app.services import edicao_paginas as ep
from app.services import layout_ocr, localizacao_exames, reenvio_service, workflow_service

CPF = "529.982.247-25"
PAGINAS = [
    ["ATESTADO DE SAUDE OCUPACIONAL", "Paciente: Fulana de Teste", f"CPF: {CPF}", "Exames complementares realizados:",
     "GLICEMIA DE JEJUM 10/12/2026", "AUDIOMETRIA TONAL 10/12/2026", "ELETROENCEFALOGRAMA 10/12/2026"],
    ["AUDIOMETRIA TONAL", "Paciente: Fulana de Teste", "LIMIARES AUDITIVOS 500 1000 2000 3000 4000 6000 8000",
     "OD 10 10 10 15 15 20 20", "OE 10 10 10 15 15 20 20", "Laudo: limiares dentro da normalidade"],
    ["LABORATORIO DE TESTE", "Paciente: Fulana de Teste", "GLICEMIA DE JEJUM", "Resultado: 90 mg/dL",
     "Valor de referencia: 70 a 99 mg/dL"],
    ["ELETROENCEFALOGRAMA", "Paciente: Fulana de Teste", "Conclusao: exame normal"],
]
EXAMES = ["GLICEMIA DE JEJUM", "AUDIOMETRIA TONAL", "ELETROENCEFALOGRAMA"]


def _ocr(paginas=PAGINAS):
    partes, caixas = [], []
    for n, linhas in enumerate(paginas, start=1):
        partes.append("\n".join([f"<!-- pagina {n} -->", *linhas]))
        caixas += [[n, 1000, 500 + i * 300, 5000, 200] for i in range(len(linhas))]
    return "\n\n".join(partes), {"versao": layout_ocr.VERSAO, "linhas": caixas}


def _pdf(total: int) -> bytes:
    escritor = PdfWriter()
    for n in range(1, total + 1):
        escritor.add_blank_page(width=100 + n, height=200)
    saida = io.BytesIO()
    escritor.write(saida)
    return saida.getvalue()


def _paginas_do_pdf(conteudo: bytes) -> list[int]:
    return [int(float(p.mediabox.width)) - 100 for p in PdfReader(io.BytesIO(conteudo)).pages]


def _resultado(**extra) -> dict:
    return {
        "status": "success", "cpf_processado": CPF, "patient_name": "Fulana de Teste",
        "exames_ocr": list(EXAMES), "exames_brnet": list(EXAMES),
        "tabela_comparacao": [{"exame": e, "status": "encontrado", "justificativa": "ok"} for e in EXAMES],
        "validation_result": {"exames_faltantes": [], "exames_extras": [], "outra_pessoa": False,
                              "data_antiga": False, "analysis": "Todos os exames obrigatórios foram enviados."},
        "analysis_details": {"match_confidence": [], "monitoramento": {"clique": 1}},
        "decisao_final": "Todos os exames obrigatórios foram enviados.",
        "ocr_result": {"text": _ocr()[0], "exames_extraidos": list(EXAMES)},
        "brmed_result": {"exames_obrigatorios": list(EXAMES), "pedido_exame_id": 7},
        **extra,
    }


def _editar(ordem, payload=None, paginas=PAGINAS):
    markdown, layout = _ocr(paginas)
    return ep.editar(payload or _resultado(), markdown, layout, _pdf(len(paginas)), ordem, "teste")


def _editado(e) -> list[int]:
    """As páginas que a tela mostra, montadas a partir do arquivo guardado."""
    return _paginas_do_pdf(ep.pdf_editado(e.payload, _pdf(4)))


def _status(payload: dict) -> dict:
    return {i["exame"]: i["status"] for i in payload["tabela_comparacao"]}


# ---------------------------------------------------------------------------
# Só a ordem
# ---------------------------------------------------------------------------

def test_reordenar_muda_pdf_texto_e_posicoes_juntos_e_mantem_o_veredito():
    e = _editar([1, 4, 2, 3])
    assert _editado(e) == [1, 4, 2, 3]
    linhas = layout_ocr.alinhar(e.markdown, e.layout)
    assert [l.pagina for l in linhas if l.texto == "ELETROENCEFALOGRAMA"] == [2]
    exames, _ = localizacao_exames.localizar_exames(linhas, e.payload)
    paginas = {x["exame"]: x["ocorrencias"][0]["pagina"] for x in exames}
    assert paginas == {"GLICEMIA DE JEJUM": 4, "AUDIOMETRIA TONAL": 3, "ELETROENCEFALOGRAMA": 2}
    assert set(_status(e.payload).values()) == {"encontrado"}
    assert e.excluidas == [] and e.exames_sem_laudo == []
    assert e.payload["ocr_result"]["text"] == e.markdown
    assert e.payload["edicao_paginas"] == {"versao": 1, "paginas_excluidas": 0, "ordem": [1, 4, 2, 3]}


def test_reordenar_troca_a_pagina_dos_avisos_e_do_motivo():
    pessoa = {"chave": "p1", "nome": "Outra", "cpf": None, "pagina": 4, "exames": [], "paginas_sem_exame": [4]}
    motivo = "Dados de outra pessoa no documento, na página 4."
    payload = _resultado(decisao_final=motivo)
    payload["analysis_details"]["outra_pessoa"] = [pessoa]
    payload["validation_result"].update(analysis=motivo, outra_pessoa=True)
    payload["tabela_comparacao"][0]["data_divergente"] = {"dias": 9, "pagina": 3}
    e = _editar([4, 1, 2, 3], payload)
    assert e.payload["analysis_details"]["outra_pessoa"][0]["pagina"] == 1
    assert e.payload["tabela_comparacao"][0]["data_divergente"]["pagina"] == 4
    assert e.payload["validation_result"]["analysis"] == "Dados de outra pessoa no documento, na página 1."
    assert e.payload["decisao_final"].endswith("na página 1.")


def test_reordenacao_do_envio_continua_apontando_para_a_pagina_de_chegada():
    payload = _resultado(reordenacao_paginas={
        "versao": 3, "ordem": [2, 1, 4, 3], "tipos": ["audiometria", "aso", "outro", "laboratorio"],
        "alterada": True, "arquivo_reordenado": True, "sinais": {},
    })
    e = _editar([1, 3, 2], payload)
    reordenacao = e.payload["reordenacao_paginas"]
    assert reordenacao["ordem"] == [2, 4, 1]
    assert e.excluidas == [{"pagina": 4, "tipo": "outro"}]
    assert ep.tipos_das_paginas(e.payload, e.markdown) == ["aso", "laboratorio", "audiometria"]


def test_arquivo_que_o_envio_nao_regravou_entra_na_ordem_do_texto_antes_da_edicao():
    payload = _resultado(reordenacao_paginas={
        "versao": 3, "ordem": [4, 3, 2, 1], "tipos": ["outro"] * 4, "alterada": True, "reordenar_na_leitura": True,
    })
    e = _editar([2, 1, 3, 4], payload)
    assert _editado(e) == [3, 4, 2, 1]
    assert "reordenar_na_leitura" not in e.payload["reordenacao_paginas"]


# ---------------------------------------------------------------------------
# Página excluída
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("pagina, exame", [(2, "AUDIOMETRIA TONAL"), (3, "GLICEMIA DE JEJUM"), (4, "ELETROENCEFALOGRAMA")])
def test_exame_cujo_laudo_saiu_deixa_de_ser_encontrado(pagina, exame):
    e = _editar([n for n in range(1, 5) if n != pagina])
    status = _status(e.payload)
    assert status.pop(exame) == "faltante"
    assert set(status.values()) == {"encontrado"}
    assert e.exames_sem_laudo == [exame]
    assert e.payload["validation_result"]["exames_faltantes"] == [exame]
    assert exame in e.payload["validation_result"]["analysis"]
    assert workflow_service.decisao_da_ia(e.payload) == "pending"
    assert len(_editado(e)) == 3
    assert {l[0] for l in e.layout["linhas"]} == {1, 2, 3}


def test_excluir_pagina_sem_laudo_nao_muda_os_exames():
    paginas = [*PAGINAS, ["VOUCHER DE ATENDIMENTO", "Clinica de Teste"]]
    e = _editar([1, 2, 3, 4], paginas=paginas)
    assert set(_status(e.payload).values()) == {"encontrado"}
    assert e.exames_sem_laudo == []
    assert workflow_service.decisao_da_ia(e.payload) == "validated"


def test_laudo_repetido_em_outra_pagina_mantem_o_exame():
    e = _editar([1, 2, 3, 4], paginas=[*PAGINAS, PAGINAS[3]])
    assert _status(e.payload)["ELETROENCEFALOGRAMA"] == "encontrado"


def test_anamnese_que_sobrou_nao_conta_como_laudo():
    paginas = [*PAGINAS, ["ANAMNESE ELETROENCEFALOGRAMA", "Dormiu bem? Sim"]]
    e = _editar([1, 2, 3, 5], paginas=paginas)
    assert _status(e.payload)["ELETROENCEFALOGRAMA"] == "faltante"


def test_exame_alem_do_previsto_sai_da_tabela():
    payload = _resultado(exames_brnet=EXAMES[:2])
    payload["tabela_comparacao"][2]["status"] = "extra_no_ocr"
    e = _editar([1, 2, 3], payload)
    assert "ELETROENCEFALOGRAMA" not in _status(e.payload)
    assert e.payload["validation_result"]["exames_faltantes"] == []


def test_faltante_do_envio_continua_faltante():
    payload = _resultado(exames_brnet=[*EXAMES, "ESPIROMETRIA"])
    payload["tabela_comparacao"].append({"exame": "ESPIROMETRIA", "status": "faltante", "justificativa": "não está"})
    e = _editar([1, 2, 3], payload)
    assert _status(e.payload)["ESPIROMETRIA"] == "faltante"
    assert e.exames_sem_laudo == ["ELETROENCEFALOGRAMA"]


def test_marca_lida_na_imagem_acompanha_a_pagina_ou_sai_com_ela():
    markdown, layout = _ocr()
    layout["marcas"] = {"oit_1b": {"resultado": "normal", "pagina": 4}}
    fica = ep.editar(_resultado(), markdown, layout, _pdf(4), [4, 1, 2, 3], "t")
    assert fica.layout["marcas"]["oit_1b"]["pagina"] == 1
    sai = ep.editar(_resultado(), markdown, layout, _pdf(4), [1, 2, 3], "t")
    assert sai.layout["marcas"] == {}


def test_sem_a_grade_do_brnet_o_documento_tambem_se_edita():
    payload = {"status": "error", "cpf_processado": CPF, "patient_name": "Fulana de Teste", "exames_ocr": EXAMES,
               "decisao_final": "Sem expedição.", "validation_result": {"exames_faltantes": [], "analysis": "Sem expedição."},
               "ocr_result": {}}
    e = _editar([1, 2, 3], payload)
    assert e.payload["decisao_final"] == "Sem expedição."
    assert workflow_service.decisao_da_ia(e.payload) == "rejected"


def test_a_edicao_nao_altera_o_resultado_recebido_e_conta_as_edicoes():
    payload = _resultado()
    primeira = _editar([1, 2, 3], payload)
    assert "edicao_paginas" not in payload and _status(payload)["ELETROENCEFALOGRAMA"] == "encontrado"
    # O arquivo guardado é sempre o mesmo, com as 4 páginas.
    segunda = ep.editar(primeira.payload, primeira.markdown, primeira.layout, _pdf(4), [3, 1], "t")
    assert segunda.payload["edicao_paginas"] == {"versao": 2, "paginas_excluidas": 2, "ordem": [3, 1]}
    assert _editado(segunda) == [3, 1]


@pytest.mark.parametrize("ordem", [[], [1, 1, 2, 3], [1, 2, 3, 9], [0, 1, 2, 3], [1, 2, 3, 4]])
def test_ordem_que_nao_serve(ordem):
    with pytest.raises(ep.EdicaoInvalida):
        _editar(ordem)


def test_pdf_com_outro_numero_de_paginas_ou_que_nao_abre():
    markdown, layout = _ocr()
    for conteudo in (_pdf(3), b"nao e pdf"):
        with pytest.raises(ep.EdicaoImpossivel):
            ep.editar(_resultado(), markdown, layout, conteudo, [2, 1, 3, 4], "t")


def test_exames_por_pagina_avisa_onde_esta_cada_laudo():
    assert ep.exames_por_pagina(_resultado(), _ocr()[0]) == {
        3: ["GLICEMIA DE JEJUM"], 2: ["AUDIOMETRIA TONAL"], 4: ["ELETROENCEFALOGRAMA"],
    }


def test_editado_nao_e_reaproveitado_no_envio_do_mesmo_arquivo():
    original = types.SimpleNamespace(id="d1", ocr_markdown="x", result_payload=_resultado())
    assert reenvio_service.resultado_reaproveitado(original) is not None
    original.result_payload["edicao_paginas"] = {"versao": 1}
    assert reenvio_service.resultado_reaproveitado(original) is None


# ---------------------------------------------------------------------------
# Rotas
# ---------------------------------------------------------------------------

class BancoFalso:
    def __init__(self, arquivo):
        markdown, self.layout = _ocr()
        self.documento = Document(
            id="d1", uploaded_by_user_id="u", filename="exame.pdf", file_path=str(arquivo), ocr_markdown=markdown,
            result_payload=_resultado(), validation_status="validated", updated_at=datetime.now(timezone.utc),
        )
        self.log, self.conflito = [], False

    def get_document_by_id(self, _id):
        return self.documento if _id == "d1" else None

    def get_document_layout(self, _id):
        return self.layout

    def edicoes_paginas(self, _id):
        return list(reversed(self.log))

    def gravar_edicao_paginas(self, _id, *, lido_em, layout, edicao, **campos):
        if self.conflito or lido_em != self.documento.updated_at:
            return None
        self.documento = self.documento.model_copy(
            update={**campos, "updated_at": self.documento.updated_at + timedelta(seconds=1)}
        )
        self.layout = layout
        self.log.append({**edicao, "editado_em": self.documento.updated_at})
        return self.documento


@pytest.fixture
def tela(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-de-teste")
    import app.core.config as config
    for chave, valor in {"APP_ENV": "test", "JWT_SECRET_KEY": "x" * 40, "DEV_AUTH_BYPASS": False,
                         "DOCUMENT_STORAGE_DIR": str(tmp_path)}.items():
        monkeypatch.setattr(config.settings, chave, valor, raising=False)
    arquivo = tmp_path / "job_exame.pdf"
    arquivo.write_bytes(_pdf(4))
    banco = BancoFalso(arquivo)
    falso = types.ModuleType("app.core.database")
    falso.user_db = banco
    monkeypatch.setitem(sys.modules, "app.core.database", falso)
    guardados = {n: sys.modules.pop(n, None) for n in ("app.core.auth", "app.api.v1.paginas")}
    rota = importlib.import_module("app.api.v1.paginas")
    auth = sys.modules["app.core.auth"]
    papel = {"atual": UserRole.CHECKER}
    aplicacao, auditoria = FastAPI(), []

    @aplicacao.middleware("http")
    async def _espia(request, call_next):
        resposta = await call_next(request)
        auditoria.append(getattr(request.state, "audit", None))
        return resposta

    aplicacao.include_router(rota.router, prefix="/v1")
    aplicacao.dependency_overrides[auth.get_current_user] = lambda: User(
        id="r1", email="revisor@exemplo.com.br", name="Revisor", role=papel["atual"], roles=[papel["atual"]]
    )
    yield types.SimpleNamespace(cliente=TestClient(aplicacao), banco=banco, pasta=tmp_path, papel=papel, auditoria=auditoria)
    for nome, modulo in guardados.items():
        sys.modules.pop(nome, None)
        if modulo is not None:
            sys.modules[nome] = modulo


URL = "/v1/documents/d1/paginas"


def _arquivo_intacto(tela):
    """O PDF guardado continua um só, completo."""
    assert [str(a) for a in tela.pasta.iterdir()] == [tela.banco.documento.file_path]
    assert _paginas_do_pdf((tela.pasta / "job_exame.pdf").read_bytes()) == [1, 2, 3, 4]


def test_rota_edita_sem_tocar_no_arquivo_e_registra_quem_foi(tela):
    r = tela.cliente.put(URL, json={"ordem": [1, 3, 2], "versao": 0})
    assert r.status_code == 200, r.text
    assert r.json()["exames_sem_laudo"] == ["ELETROENCEFALOGRAMA"]
    assert (r.json()["status_antes"], r.json()["status_depois"]) == ("validated", "pending")
    _arquivo_intacto(tela)
    assert _paginas_do_pdf(ep.pdf_editado(tela.banco.documento.result_payload, _pdf(4))) == [1, 3, 2]

    estado = tela.cliente.get(URL).json()
    assert estado["versao"] == 1 and estado["bloqueio"] is None
    linha = estado["historico"][0]
    assert linha["editado_por_email"] == "revisor@exemplo.com.br"
    assert linha["ordem"] == [1, 3, 2] and [x["pagina"] for x in linha["excluidas"]] == [4]
    trilha = tela.auditoria[0]
    assert trilha["action"] == "documents.paginas.editadas" and trilha["metadata"]["ordem"] == [1, 3, 2]
    assert "Fulana" not in str(trilha) and CPF not in str(trilha)


def test_edicoes_seguidas_valem_sobre_o_mesmo_arquivo(tela):
    for versao, ordem in enumerate([[3, 1, 4], [2, 3, 1], [3, 1]]):
        assert tela.cliente.put(URL, json={"ordem": ordem, "versao": versao}).status_code == 200
    _arquivo_intacto(tela)
    # [3, 1, 4] → [1, 4, 3] → [3, 1]
    edicao = tela.banco.documento.result_payload["edicao_paginas"]
    assert (edicao["versao"], edicao["paginas_excluidas"], edicao["ordem"]) == (3, 2, [3, 1])


def test_a_data_do_processamento_e_a_de_antes_da_primeira_edicao(tela):
    antes = tela.banco.documento.updated_at
    for versao in range(2):
        assert tela.cliente.put(URL, json={"ordem": [2, 1, 3, 4], "versao": versao}).status_code == 200
        assert tela.banco.documento.updated_at != antes
        assert tela.banco.documento.result_payload["edicao_paginas"]["processado_em"] == antes.isoformat()


@pytest.mark.parametrize("papel", [UserRole.SENDER, UserRole.CURATOR, UserRole.AUDITOR, UserRole.MEDICO])
def test_outros_cargos_nao_editam(tela, papel):
    tela.papel["atual"] = papel
    # O Auditor lê tudo o que é leitura (STC-1374), o log inclusive; os outros nem leem.
    assert tela.cliente.get(URL).status_code == (200 if papel == UserRole.AUDITOR else 403)
    assert tela.cliente.put(URL, json={"ordem": [2, 1, 3, 4]}).status_code == 403


@pytest.mark.parametrize("papel", [UserRole.ADMIN, UserRole.MANAGER, UserRole.CHECKER])
def test_cargos_que_editam(tela, papel):
    tela.papel["atual"] = papel
    assert tela.cliente.put(URL, json={"ordem": [2, 1, 3, 4]}).status_code == 200


@pytest.mark.parametrize("campos", [
    {"reviewed_by": "alguem@teste"}, {"origem": "medico"}, {"archived_at": datetime.now(timezone.utc)},
    {"validation_status": "reenvio"}, {"ocr_markdown": "texto sem marcador de página"},
])
def test_documento_que_nao_pode_ser_editado(tela, campos):
    tela.banco.documento = tela.banco.documento.model_copy(update=campos)
    assert tela.cliente.get(URL).json()["bloqueio"]
    assert tela.cliente.put(URL, json={"ordem": [2, 1, 3, 4]}).status_code == 409


def test_conflito_mantem_o_documento_no_arquivo_de_antes(tela):
    assert tela.cliente.put(URL, json={"ordem": [2, 1, 3, 4], "versao": 5}).status_code == 409
    tela.banco.conflito = True
    assert tela.cliente.put(URL, json={"ordem": [2, 1, 3, 4], "versao": 0}).status_code == 409
    _arquivo_intacto(tela)
    assert "edicao_paginas" not in tela.banco.documento.result_payload


def test_ordem_errada_documento_inexistente_e_arquivo_sumido(tela):
    assert tela.cliente.put(URL, json={"ordem": [1, 2, 3, 4]}).status_code == 422
    assert tela.cliente.put("/v1/documents/x/paginas", json={"ordem": [1]}).status_code == 404
    (tela.pasta / "job_exame.pdf").unlink()
    assert tela.cliente.put(URL, json={"ordem": [2, 1, 3, 4]}).status_code == 404


# ---------------------------------------------------------------------------
# A decisão do revisor e a abertura do PDF
# ---------------------------------------------------------------------------

def _decidir(monkeypatch, guardado, pedido, banco_recusa=False):
    """O PATCH da decisão num documento com `guardado` no banco; devolve o banco."""
    from fastapi import BackgroundTasks

    from app.models.document import DocumentUpdate
    from tests.patch_documento_falso import BancoDoPatch, carregar, documento_do_patch, usuario

    banco = BancoDoPatch(documento_do_patch(result_payload=guardado))
    if banco_recusa:
        banco.update_document = lambda **campos: None
    documents = carregar(monkeypatch, "app.api.v1.documents", banco)
    monkeypatch.setattr(documents.fila_conduta, "CONDUTA_NA_APROVACAO", False)
    asyncio.run(documents.update_document(
        document_id="doc1", payload=DocumentUpdate(**pedido), background_tasks=BackgroundTasks(),
        current_user=usuario("revisora", UserRole.CHECKER),
    ))
    return banco


EDITADO = {"edicao_paginas": {"versao": 2, "paginas_excluidas": 1, "ordem": [2, 1]}}


def test_decisao_leva_ao_banco_a_versao_que_viu_e_nao_muda_a_ordem(monkeypatch):
    tela_do_revisor = {"edicao_paginas": {"versao": 2, "ordem": [1]}}
    banco = _decidir(monkeypatch, dict(EDITADO), {"validation_status": "validated", "result_payload": tela_do_revisor})
    assert banco.gravado["versao_das_paginas"] == 2
    assert banco.gravado["result_payload"]["edicao_paginas"] == EDITADO["edicao_paginas"]


@pytest.mark.parametrize("pedido", [
    {"validation_status": "validated", "result_payload": {"edicao_paginas": {"versao": 1}}},
    {"validation_status": "rejected", "result_payload": {}},
    {"validation_status": "validated"},
])
def test_decisao_com_versao_antiga_ou_sem_versao_e_recusada(monkeypatch, pedido):
    with pytest.raises(HTTPException) as erro:
        _decidir(monkeypatch, dict(EDITADO), pedido)
    assert erro.value.status_code == 409


def test_edicao_que_entra_durante_a_decisao_recusa_a_decisao(monkeypatch):
    with pytest.raises(HTTPException) as erro:
        _decidir(monkeypatch, {}, {"validation_status": "validated", "result_payload": {}}, banco_recusa=True)
    assert erro.value.status_code == 409


def test_pdf_editado_que_nao_monta_avisa_em_vez_de_mostrar_o_completo(monkeypatch, tmp_path):
    from tests.patch_documento_falso import carregar

    documents = carregar(monkeypatch, "app.api.v1.documents")
    arquivo = tmp_path / "exame.pdf"
    arquivo.write_bytes(b"nao e pdf")
    with pytest.raises(HTTPException) as erro:
        documents._pdf_montado_na_leitura(types.SimpleNamespace(id="d1", result_payload=EDITADO), str(arquivo))
    assert erro.value.status_code == 500 and "páginas editadas" in erro.value.detail
