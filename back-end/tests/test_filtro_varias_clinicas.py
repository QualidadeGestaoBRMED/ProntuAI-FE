"""Filtro por mais de uma clínica — `GET /v1/documents/paged?clinic_id=a&clinic_id=b`.

**Por que existe.** Até 29/12/2026 o filtro de clínica de Checagem, Histórico,
Pendentes e tela do médico aceitava uma só. A tela agora manda o `clinic_id`
repetido; o handler precisa repassar todas ao banco, e a SENDER continua presa
à própria clínica, seja qual for o filtro.

Rodar sem o conftest, que importa main.py e exige DATABASE_URL:

    PYTHONPATH=back-end pytest back-end/tests/test_filtro_varias_clinicas.py -q --noconftest
"""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.models.user import User, UserRole
from tests.test_filtro_data_envio import BancoFalso, carregar


def cliente(mod, papel=UserRole.CHECKER, clinic_id=None):
    usuario = User(id="u1", email="u1@grupobrmed.com.br", name="u1", role=papel,
                   clinic_id=clinic_id, is_active=True)
    app = FastAPI()
    app.include_router(mod.router)
    app.dependency_overrides[mod.require_document_reader] = lambda: usuario
    return TestClient(app)


def test_varias_clinicas_chegam_ao_banco(monkeypatch):
    banco = BancoFalso()
    mod = carregar(monkeypatch, banco)
    resposta = cliente(mod).get("/documents/paged", params=[("clinic_id", "c1"), ("clinic_id", "c2")])
    assert resposta.status_code == 200
    assert banco.recebido["filter_clinic_id"] == ["c1", "c2"]


def test_uma_clinica_continua_valendo(monkeypatch):
    banco = BancoFalso()
    mod = carregar(monkeypatch, banco)
    cliente(mod).get("/documents/paged", params={"clinic_id": "c1"})
    assert banco.recebido["filter_clinic_id"] == ["c1"]


def test_sem_clinica_ou_vazia_nao_recorta(monkeypatch):
    banco = BancoFalso()
    mod = carregar(monkeypatch, banco)
    cliente(mod).get("/documents/paged")
    assert banco.recebido["filter_clinic_id"] is None
    cliente(mod).get("/documents/paged", params={"clinic_id": " "})
    assert banco.recebido["filter_clinic_id"] is None


def test_sender_ignora_o_filtro(monkeypatch):
    banco = BancoFalso()
    mod = carregar(monkeypatch, banco)
    cliente(mod, papel=UserRole.SENDER, clinic_id="minha").get(
        "/documents/paged", params=[("clinic_id", "c1"), ("clinic_id", "c2")]
    )
    assert banco.recebido["filter_clinic_id"] is None
    assert banco.recebido["clinic_id"] == "minha"
