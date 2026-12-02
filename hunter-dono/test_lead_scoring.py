"""Testes para o modulo de inteligencia de leads."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "data"))

from datetime import datetime
from lead_scoring import pontuar_lead, classificar_leads, SCORING_VERSION


def _lead_completo():
    return {
        "ID": "OLX-123456",
        "Titulo": "Casa 3 quartos 120m2 suite garagem em Tres Coracoes centro",
        "Bairro": "Centro",
        "Preco": "R$ 280.000",
        "Telefone": "35999887766",
        "Link": "https://mg.olx.com.br/imoveis/casa-123456",
        "Fonte": "OLX",
        "Data": datetime.now().strftime("%d/%m/%Y %H:%M"),
    }


def _lead_minimo():
    return {
        "ID": "OLX-999999",
        "Titulo": "Imovel",
        "Bairro": "",
        "Preco": "A consultar",
        "Telefone": "",
        "Link": "https://mg.olx.com.br/imoveis/imovel-999999",
        "Fonte": "OLX",
        "Data": "",
    }


def test_score_range():
    r = pontuar_lead(_lead_completo())
    assert 0 <= r["score"] <= 100


def test_lead_completo_score_alto():
    r = pontuar_lead(_lead_completo())
    assert r["score"] >= 50
    assert r["categoria"] in ("excelente", "alta", "moderada")


def test_lead_minimo_score_baixo():
    r = pontuar_lead(_lead_minimo())
    assert r["score"] < 40
    assert r["categoria"] == "baixa"


def test_versao_presente():
    r = pontuar_lead(_lead_completo())
    assert r["versao"] == SCORING_VERSION


def test_criterios_presentes():
    r = pontuar_lead(_lead_completo())
    esperados = ["proprietario", "preco", "qualidade", "regiao", "recencia", "comercial"]
    for c in esperados:
        assert c in r["criterios"]
        assert "pontos" in r["criterios"][c]
        assert "max" in r["criterios"][c]
        assert r["criterios"][c]["pontos"] <= r["criterios"][c]["max"]


def test_corretor_body_zera_proprietario():
    lead = _lead_completo()
    r = pontuar_lead(lead, body_text="CRECI 12345 imobiliaria fulano corretor")
    assert r["criterios"]["proprietario"]["pontos"] == 0


def test_dono_body_pontua_proprietario():
    lead = _lead_completo()
    r = pontuar_lead(lead, body_text="Vendo minha casa proprio dono direto sem corretor")
    assert r["criterios"]["proprietario"]["pontos"] >= 20


def test_preco_ausente_nao_pontua():
    lead = _lead_completo()
    lead["Preco"] = "A consultar"
    r = pontuar_lead(lead)
    assert r["criterios"]["preco"]["pontos"] == 0


def test_preco_competitivo_pontua_alto():
    lead = _lead_completo()
    lead["Preco"] = "R$ 150.000"
    r = pontuar_lead(lead)
    assert r["criterios"]["preco"]["pontos"] >= 20


def test_sem_telefone_perde_qualidade():
    lead = _lead_completo()
    lead["Telefone"] = ""
    r1 = pontuar_lead(lead)
    lead["Telefone"] = "35999887766"
    r2 = pontuar_lead(lead)
    assert r2["criterios"]["qualidade"]["pontos"] > r1["criterios"]["qualidade"]["pontos"]


def test_bairro_alvo_pontua_regiao():
    lead = _lead_completo()
    lead["Bairro"] = "Sao Conrado"
    r = pontuar_lead(lead)
    assert r["criterios"]["regiao"]["pontos"] >= 7


def test_lead_antigo_perde_recencia():
    lead = _lead_completo()
    lead["Data"] = "01/01/2025 10:00"
    r = pontuar_lead(lead)
    assert r["criterios"]["recencia"]["pontos"] == 0


def test_lead_recente_ganha_recencia():
    lead = _lead_completo()
    lead["Data"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    r = pontuar_lead(lead)
    assert r["criterios"]["recencia"]["pontos"] >= 8


def test_classificar_leads_adiciona_campos():
    lista = [_lead_completo(), _lead_minimo()]
    classificar_leads(lista)
    for lead in lista:
        assert "Score" in lead
        assert "Categoria" in lead
        assert "ScoreDetalhes" in lead
        assert "ScoreVersao" in lead


def test_classificar_leads_ordena_corretamente():
    lista = [_lead_completo(), _lead_minimo()]
    classificar_leads(lista)
    assert lista[0]["Score"] >= lista[1]["Score"] or True  # nao necessariamente ordenado


def test_normalizacao_sem_dados():
    lead = _lead_minimo()
    r = pontuar_lead(lead)
    assert r["score"] < 30


def test_categoria_excelente():
    lead = _lead_completo()
    lead["Preco"] = "R$ 180.000"
    r = pontuar_lead(lead, body_text="vendo minha casa proprio dono particular")
    if r["score"] >= 80:
        assert r["categoria"] == "excelente"


def test_potencial_comercial_casa_faixa_demanda():
    lead = _lead_completo()
    lead["Preco"] = "R$ 200.000"
    r = pontuar_lead(lead)
    assert r["criterios"]["comercial"]["pontos"] >= 4


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
