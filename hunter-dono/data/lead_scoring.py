"""
Modulo de inteligencia de leads - Sistema de pontuacao automatica.
Analisa cada imovel captado e atribui score de 0 a 100.
"""

import re
from datetime import datetime

SCORING_VERSION = "1.0"

PALAVRAS_CORRETOR_SCORE = [
    "creci", "imobiliária", "imobiliaria", "corretor", "corretora",
    "corretagem", "plantão", "plantao", "construtora", "incorporadora",
    "assessoria imobiliária", "assessoria imobiliaria",
    "consultoria imobiliária", "consultoria imobiliaria",
    "imóveis ltda", "imoveis ltda",
]

SINAIS_PROPRIETARIO = [
    "proprietário", "proprietario", "dono", "próprio dono",
    "proprio dono", "vendo minha", "vendo meu", "minha casa",
    "meu apartamento", "meu terreno", "meu imóvel", "meu imovel",
    "direto com dono", "direto com proprietário", "direto com proprietario",
    "sem corretor", "sem intermediário", "sem intermediario",
    "particular", "venda direta",
]

BAIRROS_ALVO_TC = [
    "centro", "jardim america", "jardim américa", "canto do rio",
    "jardim paraiso", "jardim paraíso", "santa tereza", "santa teresa",
    "jardim country", "são conrado", "sao conrado", "parque bandeirantes",
    "vila amoreli", "cinturão verde", "cinturao verde", "novo horizonte",
    "rio do peixe", "residencial dharma",
]

CATEGORIAS = {
    "excelente": (80, 100),
    "alta": (60, 79),
    "moderada": (40, 59),
    "baixa": (0, 39),
}


def _extrair_numero_preco(preco_str):
    if not preco_str or preco_str == "A consultar":
        return None
    numeros = re.sub(r"[^\d]", "", preco_str)
    if not numeros:
        return None
    try:
        return int(numeros)
    except ValueError:
        return None


def _dias_desde_publicacao(data_str):
    if not data_str:
        return None
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(data_str.strip(), fmt)
            return (datetime.now() - dt).days
        except ValueError:
            continue
    return None


def _pontuar_proprietario(lead, body_lower):
    """Ate 25 pontos — possibilidade de ser proprietario direto."""
    pontos = 0
    motivos_pos = []
    motivos_neg = []

    tem_sinal_dono = any(p in body_lower for p in SINAIS_PROPRIETARIO)
    tem_sinal_corretor = any(p in body_lower for p in PALAVRAS_CORRETOR_SCORE)
    if tem_sinal_corretor and tem_sinal_dono:
        tem_sinal_corretor = False

    if tem_sinal_corretor:
        pontos = 0
        motivos_neg.append("Sinais de corretor/imobiliaria detectados")
    elif tem_sinal_dono:
        pontos = 22
        motivos_pos.append("Sinais de proprietario direto no anuncio")
    else:
        pontos = 12
        motivos_pos.append("Sem indicacao de corretor (neutro)")

    titulo_lower = lead.get("Titulo", "").lower()
    if any(p in titulo_lower for p in SINAIS_PROPRIETARIO):
        pontos = min(pontos + 3, 25)
        motivos_pos.append("Titulo sugere proprietario direto")

    return pontos, motivos_pos, motivos_neg


def _pontuar_preco(lead, preco_maximo=500000):
    """Ate 25 pontos — competitividade do preco."""
    pontos = 0
    motivos_pos = []
    motivos_neg = []

    valor = _extrair_numero_preco(lead.get("Preco", ""))
    if valor is None:
        motivos_neg.append("Preco nao informado")
        return 0, motivos_pos, motivos_neg

    motivos_pos.append(f"Preco informado: R$ {valor:,.0f}".replace(",", "."))

    if valor <= preco_maximo * 0.5:
        pontos = 25
        motivos_pos.append("Preco muito competitivo (abaixo de 50% do teto)")
    elif valor <= preco_maximo * 0.7:
        pontos = 20
        motivos_pos.append("Preco competitivo (abaixo de 70% do teto)")
    elif valor <= preco_maximo * 0.85:
        pontos = 15
        motivos_pos.append("Preco na media da regiao")
    elif valor <= preco_maximo:
        pontos = 10
        motivos_pos.append("Preco proximo ao teto")
    else:
        pontos = 3
        motivos_neg.append("Preco acima do teto configurado")

    return pontos, motivos_pos, motivos_neg


def _pontuar_qualidade(lead):
    """Ate 15 pontos — qualidade das informacoes do anuncio."""
    pontos = 0
    motivos_pos = []
    motivos_neg = []

    titulo = lead.get("Titulo", "")
    if len(titulo) > 30:
        pontos += 4
        motivos_pos.append("Titulo descritivo")
    elif len(titulo) > 10:
        pontos += 2
        motivos_pos.append("Titulo basico")
    else:
        motivos_neg.append("Titulo muito curto ou ausente")

    if lead.get("Telefone"):
        pontos += 4
        motivos_pos.append("Telefone disponivel")
    else:
        motivos_neg.append("Telefone nao disponivel")

    preco = lead.get("Preco", "A consultar")
    if preco and preco != "A consultar":
        pontos += 4
        motivos_pos.append("Preco informado no anuncio")
    else:
        motivos_neg.append("Preco nao informado")

    titulo_lower = titulo.lower()
    detalhes = 0
    if re.search(r"\d+\s*quarto", titulo_lower):
        detalhes += 1
    if re.search(r"\d+\s*m[²2]|\d+\s*metro", titulo_lower):
        detalhes += 1
    if re.search(r"su[ií]te", titulo_lower):
        detalhes += 1
    if re.search(r"garagem|vaga", titulo_lower):
        detalhes += 1

    if detalhes >= 2:
        pontos += 3
        motivos_pos.append(f"{detalhes} detalhes do imovel mencionados")
    elif detalhes == 1:
        pontos += 1
        motivos_pos.append("1 detalhe do imovel mencionado")
    else:
        motivos_neg.append("Sem detalhes (quartos, area, etc)")

    return min(pontos, 15), motivos_pos, motivos_neg


def _pontuar_regiao(lead):
    """Ate 15 pontos — compatibilidade com a regiao desejada."""
    pontos = 0
    motivos_pos = []
    motivos_neg = []

    bairro = (lead.get("Bairro", "") or "").lower()
    titulo_lower = lead.get("Titulo", "").lower()
    texto_combinado = f"{bairro} {titulo_lower}"

    bairro_identificado = any(b in texto_combinado for b in BAIRROS_ALVO_TC)

    if "três corações" in texto_combinado or "tres coracoes" in texto_combinado:
        pontos += 8
        motivos_pos.append("Localizado em Tres Coracoes")
    else:
        pontos += 3
        motivos_neg.append("Cidade nao confirmada explicitamente no texto")

    if bairro_identificado:
        pontos += 7
        motivos_pos.append(f"Bairro identificado: {bairro}")
    elif bairro and bairro not in ("três corações", "tres coracoes"):
        pontos += 4
        motivos_pos.append(f"Bairro informado: {bairro}")
    else:
        motivos_neg.append("Bairro especifico nao identificado")

    return min(pontos, 15), motivos_pos, motivos_neg


def _pontuar_recencia(lead):
    """Ate 10 pontos — recencia do anuncio."""
    pontos = 0
    motivos_pos = []
    motivos_neg = []

    dias = _dias_desde_publicacao(lead.get("Data", ""))
    if dias is None:
        motivos_neg.append("Data de captacao indisponivel")
        return 0, motivos_pos, motivos_neg

    if dias <= 1:
        pontos = 10
        motivos_pos.append("Captado hoje ou ontem")
    elif dias <= 3:
        pontos = 8
        motivos_pos.append(f"Captado ha {dias} dias")
    elif dias <= 7:
        pontos = 6
        motivos_pos.append(f"Captado ha {dias} dias")
    elif dias <= 14:
        pontos = 4
        motivos_pos.append(f"Captado ha {dias} dias")
    elif dias <= 30:
        pontos = 2
        motivos_neg.append(f"Captado ha {dias} dias (antigo)")
    else:
        pontos = 0
        motivos_neg.append(f"Captado ha {dias} dias (muito antigo)")

    return pontos, motivos_pos, motivos_neg


def _pontuar_comercial(lead):
    """Ate 10 pontos — potencial comercial estimado."""
    pontos = 0
    motivos_pos = []
    motivos_neg = []

    titulo_lower = lead.get("Titulo", "").lower()

    valor = _extrair_numero_preco(lead.get("Preco", ""))
    if valor and 80000 <= valor <= 400000:
        pontos += 4
        motivos_pos.append("Faixa de preco com alta demanda")
    elif valor and valor < 80000:
        pontos += 2
        motivos_pos.append("Preco acessivel (demanda especifica)")
    elif valor and valor > 400000:
        pontos += 1
        motivos_neg.append("Faixa de preco com menos compradores")
    else:
        motivos_neg.append("Preco indisponivel para avaliar demanda")

    tipos_alta_demanda = ["casa", "apartamento"]
    tipos_media_demanda = ["terreno", "lote", "kitnet", "loft"]
    if any(t in titulo_lower for t in tipos_alta_demanda):
        pontos += 3
        motivos_pos.append("Tipo de imovel com alta procura")
    elif any(t in titulo_lower for t in tipos_media_demanda):
        pontos += 2
        motivos_pos.append("Tipo de imovel com procura moderada")
    else:
        pontos += 1

    detalhes = sum([
        bool(re.search(r"\d+\s*quarto", titulo_lower)),
        bool(re.search(r"\d+\s*m[²2]|\d+\s*metro", titulo_lower)),
        bool(lead.get("Telefone")),
        bool(lead.get("Preco") and lead["Preco"] != "A consultar"),
    ])
    if detalhes >= 3:
        pontos += 3
        motivos_pos.append("Anuncio bem completo facilita negociacao")
    elif detalhes >= 1:
        pontos += 1

    return min(pontos, 10), motivos_pos, motivos_neg


def pontuar_lead(lead, body_text=""):
    """
    Calcula a pontuacao de um lead (0-100).

    Args:
        lead: dict com campos ID, Titulo, Bairro, Preco, Telefone, Link, Data
        body_text: texto completo da pagina do anuncio (quando disponivel)

    Returns:
        dict com score, categoria, detalhes por criterio, e versao
    """
    body_lower = (body_text or lead.get("Titulo", "")).lower()

    criterios = {}

    p, pos, neg = _pontuar_proprietario(lead, body_lower)
    criterios["proprietario"] = {"pontos": p, "max": 25, "positivos": pos, "negativos": neg}

    p, pos, neg = _pontuar_preco(lead)
    criterios["preco"] = {"pontos": p, "max": 25, "positivos": pos, "negativos": neg}

    p, pos, neg = _pontuar_qualidade(lead)
    criterios["qualidade"] = {"pontos": p, "max": 15, "positivos": pos, "negativos": neg}

    p, pos, neg = _pontuar_regiao(lead)
    criterios["regiao"] = {"pontos": p, "max": 15, "positivos": pos, "negativos": neg}

    p, pos, neg = _pontuar_recencia(lead)
    criterios["recencia"] = {"pontos": p, "max": 10, "positivos": pos, "negativos": neg}

    p, pos, neg = _pontuar_comercial(lead)
    criterios["comercial"] = {"pontos": p, "max": 10, "positivos": pos, "negativos": neg}

    score = sum(c["pontos"] for c in criterios.values())
    score = max(0, min(100, score))

    categoria = "baixa"
    for cat, (lo, hi) in CATEGORIAS.items():
        if lo <= score <= hi:
            categoria = cat
            break

    return {
        "score": score,
        "categoria": categoria,
        "criterios": criterios,
        "versao": SCORING_VERSION,
    }


def classificar_leads(leads_list, body_texts=None):
    """
    Pontua uma lista de leads.

    Args:
        leads_list: lista de dicts de lead
        body_texts: dict {lead_id: body_text} opcional

    Returns:
        lista de leads com campos Score, Categoria, ScoreDetalhes adicionados
    """
    body_texts = body_texts or {}

    for lead in leads_list:
        lid = lead.get("ID", "")
        body = body_texts.get(lid, "")
        resultado = pontuar_lead(lead, body)
        lead["Score"] = resultado["score"]
        lead["Categoria"] = resultado["categoria"]
        lead["ScoreDetalhes"] = resultado
        lead["ScoreVersao"] = resultado["versao"]

    return leads_list
