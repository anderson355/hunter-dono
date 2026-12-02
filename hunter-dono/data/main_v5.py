
import os
import re
import sys
import time
import logging
import pandas as pd
try:
    import pywhatkit
except ImportError:
    pywhatkit = None

from datetime import datetime
from urllib.parse import urljoin, urlparse
from pathlib import Path
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from lead_scoring import classificar_leads, pontuar_lead

# =====================================================
# ELEVVO HUNTER X — REAL ESTATE INTELLIGENCE
# Local: Três Corações - MG
# Fonte: OLX
# Filtros: anti-corretor + bairros + telefone dono
# Saída: Excel + Dashboard + WhatsApp
# =====================================================

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

CONFIG = {
    "cidade": "Tres Coracoes",
    "limite": 50,
    "preco_maximo": 500000,
    "pasta": str(Path(__file__).resolve().parent),
    "arquivo": "leads_imobiliarios.xlsx",
    "headless": False,
    "paginas": 10,
    "pausa": 4,
}

BAIRROS_ALVO = [
    "tres coracoes",
    "três corações",
    "jardim america",
    "jardim américa",
    "canto do rio",
    "jardim paraiso",
    "jardim paraíso",
    "centro",
    "santa tereza",
    "santa teresa",
    "jardim country",
]

PALAVRAS_CORRETOR = [
    "creci",
    "imobiliária",
    "imobiliaria",
    "imobiliarias",
    "corretor",
    "corretora",
    "corretagem",
    "plantão",
    "plantao",
    "imóveis ltda",
    "imoveis ltda",
    "construtora",
    "incorporadora",
    "empreendimento",
    "assessoria imobiliária",
    "assessoria imobiliaria",
    "consultoria imobiliária",
    "consultoria imobiliaria",
]

CIDADES_ALVO = [
    "três corações",
    "tres coracoes",
    "três coraçoes",
    "3 corações",
    "3 coracoes",
]

REGEX_TELEFONE = re.compile(
    r"(?:\+?55\s?)?"
    r"\(?\d{2}\)?\s?"
    r"(?:9\s?\d{4}[\s.-]?\d{4}|\d{4}[\s.-]?\d{4})"
)

COLUNAS = [
    "ID",
    "Titulo",
    "Bairro",
    "Preco",
    "Telefone",
    "Link",
    "Fonte",
    "Data",
    "Score",
    "Categoria",
    "ScoreVersao",
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%H:%M:%S",
)

URL_BASE = (
    "https://www.olx.com.br/imoveis/venda/estado-mg"
)

leads = []
links_processados = set()

estatisticas = {
    "encontrados": 0,
    "validos": 0,
    "duplicados": 0,
    "descartados_corretor": 0,
    "descartados_bairro": 0,
    "descartados_link": 0,
    "erros": 0,
}


# =====================================================
# FUNÇÕES AUXILIARES
# =====================================================

def limpar_texto(texto):
    if not texto:
        return ""
    return re.sub(r"\s+", " ", texto).strip()


def normalizar_link(link):
    if not link:
        return ""
    link = urljoin("https://www.olx.com.br", link)
    parsed = urlparse(link)
    if not parsed.netloc.endswith("olx.com.br"):
        return ""
    path = parsed.path.rstrip("/")
    if not path:
        return ""
    return parsed.scheme + "://" + parsed.netloc + path


REGEX_VI_ID = re.compile(r"^/vi/(\d+)$")
REGEX_SLUG_ID = re.compile(r"-(\d{6,})$")

def eh_link_anuncio(link):
    """Valida se o link é de um anúncio individual da OLX."""
    if not link:
        return False
    parsed = urlparse(link)
    dominio = parsed.netloc
    if not dominio.endswith("olx.com.br"):
        return False
    path = parsed.path.rstrip("/")
    if REGEX_VI_ID.match(path):
        return True
    if dominio in ("conta.olx.com.br", "chat.olx.com.br",
                    "ajuda.olx.com.br", "planoprofissional.olx.com.br",
                    "www2.olx.com.br", "meus-pedidos.olx.com.br"):
        return False
    if "/imoveis/" in path:
        slug = path.rsplit("/", 1)[-1]
        return bool(REGEX_SLUG_ID.search(slug))
    return False


def gerar_id_estavel(link):
    """Gera um ID determinístico a partir da URL do anúncio."""
    path = urlparse(link).path.rstrip("/")
    vi_match = REGEX_VI_ID.match(path)
    if vi_match:
        return "OLX-" + vi_match.group(1)
    slug = path.rsplit("/", 1)[-1]
    slug_match = REGEX_SLUG_ID.search(slug)
    if slug_match:
        return "OLX-" + slug_match.group(1)
    if slug:
        safe = re.sub(r"[^A-Za-z0-9_-]", "", slug)[:40]
        if safe:
            return "OLX-" + safe
    import hashlib
    digest = hashlib.sha256(link.encode("utf-8")).hexdigest()[:16].upper()
    return "OLX-" + digest


def extrair_preco(texto):
    if not texto:
        return "A consultar"
    encontrados = re.findall(r"R\$\s?[\d.]+(?:,\d{2})?", texto)
    return encontrados[0] if encontrados else "A consultar"


def extrair_bairro(texto):
    if not texto:
        return ""
    texto_lower = texto.lower()
    for bairro in BAIRROS_ALVO:
        if bairro in texto_lower:
            return bairro.title()
    return ""


def extrair_telefone(texto):
    if not texto:
        return ""
    match = REGEX_TELEFONE.search(texto)
    if match:
        numeros = re.sub(r"[^\d]", "", match.group())
        if len(numeros) >= 10:
            return numeros
    return ""


def eh_corretor(texto):
    texto_lower = texto.lower()
    return any(palavra in texto_lower for palavra in PALAVRAS_CORRETOR)


def validar_preco(preco):
    if preco == "A consultar":
        return True
    numeros = re.sub(r"[^\d]", "", preco)
    try:
        return int(numeros) <= CONFIG["preco_maximo"]
    except ValueError:
        return True


# =====================================================
# EXTRAÇÃO DE ANÚNCIOS
# =====================================================

def extrair_cards(page):
    seletores = [
        'a[data-testid="adcard-link"]',
        'section.olx-adcard a.olx-adcard__link',
        'a.olx-adcard__link',
        '[class*="adListContainer"] a[href*="/imoveis/"]',
        'section[class*="adcard"] a[href*="/imoveis/"]',
        'a[href*="/imoveis/"][title]',
    ]
    for seletor in seletores:
        try:
            cards = page.locator(seletor)
            quantidade = cards.count()
            if quantidade > 0:
                logging.info(f"Seletor: {seletor} | {quantidade} cards")
                return cards
        except Exception:
            continue
    return None


def extrair_localizacao_card(card):
    """Extrai a localização do card OLX (elemento p.olx-adcard__location no section pai)."""
    try:
        section = card.locator("xpath=ancestor::section[contains(@class,'olx-adcard')]").first
        loc_el = section.locator("p.olx-adcard__location").first
        return limpar_texto(loc_el.inner_text(timeout=3000))
    except Exception:
        pass
    try:
        loc_el = card.locator("xpath=following::p[contains(@class,'olx-adcard__location')]").first
        return limpar_texto(loc_el.inner_text(timeout=3000))
    except Exception:
        return ""


CIDADES_ALVO_URL = [
    "tres-coracoes",
    "3-coracoes",
    "tres+coracoes",
]


def eh_cidade_alvo(localizacao, link="", texto=""):
    """Verifica se pertence a Três Corações (localização, URL ou texto)."""
    for fonte in (localizacao, texto):
        if fonte:
            fonte_lower = fonte.lower()
            if any(c in fonte_lower for c in CIDADES_ALVO):
                return True
    if link:
        link_lower = link.lower()
        if any(c in link_lower for c in CIDADES_ALVO_URL):
            return True
    return False


def processar_anuncio(card):
    try:
        link_original = card.get_attribute("href")
        link = normalizar_link(link_original)

        if not link:
            if estatisticas.get("_link_vazio", 0) < 3:
                estatisticas["_link_vazio"] = estatisticas.get("_link_vazio", 0) + 1
                logging.warning(f"Link vazio. Original: {link_original}")
            return None

        if not eh_link_anuncio(link):
            estatisticas["descartados_link"] += 1
            if estatisticas["descartados_link"] <= 3:
                logging.warning(f"Link rejeitado: {link}")
            return None

        if link in links_processados:
            estatisticas["duplicados"] += 1
            return None

        links_processados.add(link)

        texto = limpar_texto(card.inner_text(timeout=5000))
        if len(texto) < 10:
            titulo_attr = card.get_attribute("title") or ""
            if titulo_attr:
                texto = titulo_attr
            else:
                try:
                    section = card.locator(
                        "xpath=ancestor::section[contains(@class,'olx-adcard')]"
                    ).first
                    texto = limpar_texto(section.inner_text(timeout=5000))
                except Exception:
                    pass
        if len(texto) < 10:
            slug = urlparse(link).path.rstrip("/").rsplit("/", 1)[-1]
            texto = slug.replace("-", " ").rsplit(" ", 1)[0]
        if len(texto) < 5:
            return None

        localizacao = extrair_localizacao_card(card)
        if not eh_cidade_alvo(localizacao, link, texto):
            estatisticas["descartados_bairro"] += 1
            if estatisticas["descartados_bairro"] <= 10:
                logging.info(f"  Fora de TC: [{localizacao}] | {link}")
            return None

        if eh_corretor(texto):
            estatisticas["descartados_corretor"] += 1
            logging.info(f"  Descartado (corretor): {texto[:60]}")
            return None

        bairro = extrair_bairro(texto)
        if not bairro:
            bairro = localizacao if localizacao else "Três Corações"

        preco = extrair_preco(texto)
        if not validar_preco(preco):
            return None

        telefone = extrair_telefone(texto)
        titulo = texto[:180]
        lead_id = gerar_id_estavel(link)

        lead = {
            "ID": lead_id,
            "Titulo": titulo,
            "Bairro": bairro,
            "Preco": preco,
            "Telefone": telefone,
            "Link": link,
            "Fonte": "OLX",
            "Data": datetime.now().strftime("%d/%m/%Y %H:%M"),
        }

        return lead

    except Exception as erro:
        estatisticas["erros"] += 1
        logging.warning(f"Erro ao processar: {erro}")
        return None


# =====================================================
# BUSCA NA OLX
# =====================================================

def carregar_leads_existentes():
    """Carrega leads de execuções anteriores para evitar duplicatas entre runs."""
    caminho = os.path.join(CONFIG["pasta"], CONFIG["arquivo"])
    if not os.path.exists(caminho):
        return
    try:
        df = pd.read_excel(caminho)
        if "Link" in df.columns:
            for link in df["Link"].dropna():
                links_processados.add(str(link).strip())
            logging.info(
                f"{len(links_processados)} links de execuções anteriores carregados."
            )
    except Exception as erro:
        logging.warning(f"Não foi possível carregar leads anteriores: {erro}")


def aguardar_cloudflare(page, timeout=30):
    """Espera o challenge do Cloudflare resolver (até timeout segundos)."""
    for _ in range(timeout):
        titulo = page.title().lower()
        if "blocked" in titulo or "just a moment" in titulo or "attention" in titulo:
            page.wait_for_timeout(1000)
            continue
        body = page.inner_text("body", timeout=2000)
        if "sorry, you have been blocked" in body.lower():
            page.wait_for_timeout(1000)
            continue
        return True
    return False


REGEX_PRECO_PAGINA = re.compile(r"R\$\s?[\d.]+(?:,\d{2})?")


REGEX_TEL_FORMATADO = re.compile(
    r"\(?\d{2}\)?\s?9\s?\d{4}[\s.-]\d{4}"
    r"|\(?\d{2}\)?\s?\d{4}[\s.-]\d{4}"
)


INDICADORES_PROFISSIONAL = [
    "profissional",
    "plano profissional",
    "loja online",
    "ver todos os anúncios",
    "ver todos os anuncios",
]


def extrair_dados_pagina(page, link):
    """Abre a página do anúncio e extrai preço, telefone e tipo de vendedor."""
    preco = "A consultar"
    telefone = ""
    eh_dono = True

    try:
        page.goto(link, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)

        body_text = page.inner_text("body", timeout=5000)

        precos = REGEX_PRECO_PAGINA.findall(body_text)
        if precos:
            preco = precos[0]

        body_lower = body_text.lower()
        if eh_corretor(body_text):
            eh_dono = False
        elif any(ind in body_lower for ind in INDICADORES_PROFISSIONAL):
            eh_dono = False

        tel_match = REGEX_TEL_FORMATADO.search(body_text)
        if tel_match:
            numeros = re.sub(r"[^\d]", "", tel_match.group())
            if 10 <= len(numeros) <= 11:
                telefone = numeros

        try:
            tel_btn = page.locator(
                'button:has-text("telefone"), '
                'button:has-text("Telefone"), '
                'a:has-text("Ver telefone"), '
                '[data-testid="phone-button"]'
            ).first
            if tel_btn.is_visible(timeout=2000):
                tel_btn.click()
                page.wait_for_timeout(2000)
                body_after = page.inner_text("body", timeout=3000)
                tel_match2 = REGEX_TEL_FORMATADO.search(body_after)
                if tel_match2:
                    numeros2 = re.sub(r"[^\d]", "", tel_match2.group())
                    if 10 <= len(numeros2) <= 11:
                        telefone = numeros2
        except Exception:
            pass

    except Exception as erro:
        logging.warning(f"Erro ao enriquecer {link[:60]}: {erro}")

    return preco, telefone, eh_dono


def _telefone_valido(tel):
    """Verifica se o telefone parece real (10-11 dígitos, não é ID de anúncio)."""
    if not tel:
        return False
    digitos = re.sub(r"[^\d]", "", str(tel).split(".")[0])
    if len(digitos) < 10 or len(digitos) > 11:
        return False
    if REGEX_SLUG_ID.search("-" + digitos):
        return False
    return True


def enriquecer_leads(page):
    """Abre cada lead para buscar preço e telefone na página do anúncio."""
    caminho = os.path.join(CONFIG["pasta"], CONFIG["arquivo"])
    if os.path.exists(caminho) and not leads:
        try:
            df = pd.read_excel(caminho)
            for _, row in df.iterrows():
                tel_raw = row.get("Telefone")
                if pd.notna(tel_raw):
                    tel_str = str(int(float(tel_raw))) if isinstance(tel_raw, float) else str(tel_raw)
                else:
                    tel_str = ""
                if not _telefone_valido(tel_str):
                    tel_str = ""

                leads.append({
                    "ID": str(row.get("ID", "")),
                    "Titulo": str(row.get("Titulo", "")),
                    "Bairro": str(row.get("Bairro", "")),
                    "Preco": str(row.get("Preco", "A consultar")),
                    "Telefone": tel_str,
                    "Link": str(row.get("Link", "")),
                    "Fonte": str(row.get("Fonte", "OLX")),
                    "Data": str(row.get("Data", "")),
                })
            logging.info(f"Carregados {len(leads)} leads existentes para enriquecimento.")
        except Exception as erro:
            logging.warning(f"Erro ao carregar leads para enriquecer: {erro}")

    if not leads:
        return

    pendentes = [l for l in leads if l["Preco"] == "A consultar" or not l["Telefone"]]
    if not pendentes:
        logging.info("Todos os leads ja possuem preco e telefone.")
        return

    logging.info(f"Enriquecendo {len(pendentes)} leads com preco/telefone...")

    for lead in pendentes:
        link = lead["Link"]
        logging.info(f"  Abrindo: {lead['ID']}...")

        preco, telefone, eh_dono = extrair_dados_pagina(page, link)

        if not eh_dono:
            logging.info(f"  -> REMOVIDO (imobiliaria/corretor): {lead['ID']}")
            leads.remove(lead)
            estatisticas["descartados_corretor"] += 1
            time.sleep(2)
            continue

        if preco != "A consultar":
            lead["Preco"] = preco
        if telefone and not lead["Telefone"]:
            lead["Telefone"] = telefone

        logging.info(
            f"  -> Preco: {lead['Preco']} | Tel: {lead['Telefone'] or 'N/A'} | Dono: Sim"
        )
        time.sleep(2)


def buscar_anuncios():
    logging.info("Iniciando navegador...")
    carregar_leads_existentes()

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=CONFIG["headless"],
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="pt-BR",
            viewport={"width": 1366, "height": 768},
        )
        page = context.new_page()

        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        """)

        TERMOS_BUSCA = [
            "tres+coracoes",
            "imovel+tres+coracoes",
            "casa+tres+coracoes",
            "terreno+tres+coracoes",
            "apartamento+tres+coracoes",
        ]

        try:
            for termo in TERMOS_BUSCA:
                if len(leads) >= CONFIG["limite"]:
                    break
                logging.info(f"--- Buscando: q={termo} ---")

                for numero_pagina in range(1, CONFIG["paginas"] + 1):
                    if len(leads) >= CONFIG["limite"]:
                        break

                    url = (
                        f"{URL_BASE}"
                        f"?o={numero_pagina}"
                        f"&pe={CONFIG['preco_maximo']}"
                        f"&q={termo}"
                    )

                    logging.info(f"Pagina {numero_pagina}/{CONFIG['paginas']}...")

                    try:
                        resposta = page.goto(
                            url,
                            wait_until="domcontentloaded",
                            timeout=60000,
                        )

                        if not aguardar_cloudflare(page, timeout=15):
                            logging.warning("Cloudflare bloqueou. Aguardando mais...")
                            page.wait_for_timeout(5000)
                            if not aguardar_cloudflare(page, timeout=15):
                                logging.error("Cloudflare nao liberou. Abortando.")
                                break

                        if resposta and resposta.status >= 400:
                            logging.warning(f"HTTP {resposta.status}")
                            time.sleep(5)
                            continue

                        page.wait_for_timeout(5000)
                        cards = extrair_cards(page)

                        if cards is None:
                            logging.warning("Nenhum card nesta pagina.")
                            continue

                        quantidade = cards.count()
                        estatisticas["encontrados"] += quantidade
                        logging.info(f"{quantidade} anuncios encontrados.")

                        for indice in range(quantidade):
                            if len(leads) >= CONFIG["limite"]:
                                break

                            card = cards.nth(indice)
                            lead = processar_anuncio(card)

                            if lead:
                                leads.append(lead)
                                estatisticas["validos"] += 1
                                logging.info(
                                    f"Lead {lead['ID']}: {lead['Titulo'][:55]}"
                                )

                        time.sleep(CONFIG["pausa"])

                    except PlaywrightTimeoutError:
                        logging.warning("Timeout ao carregar pagina.")
                        time.sleep(5)

                    except Exception as erro:
                        estatisticas["erros"] += 1
                        logging.error(str(erro))
                        try:
                            page = context.new_page()
                            page.add_init_script(
                                "Object.defineProperty(navigator, 'webdriver', "
                                "{ get: () => undefined });"
                            )
                            time.sleep(5)
                        except Exception:
                            logging.error("Nao foi possivel recriar pagina. Encerrando.")
                            break

            enriquecer_leads(page)

        finally:
            browser.close()


# =====================================================
# EXPORTAÇÃO EXCEL
# =====================================================

def salvar_planilha():
    caminho = os.path.join(CONFIG["pasta"], CONFIG["arquivo"])

    df = pd.DataFrame(leads, columns=COLUNAS)

    if not df.empty:
        df = df.drop_duplicates(subset=["Link"])

    with pd.ExcelWriter(caminho, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Leads")

        ws = writer.sheets["Leads"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        larguras = {
            "A": 8,
            "B": 45,
            "C": 22,
            "D": 18,
            "E": 18,
            "F": 65,
            "G": 12,
            "H": 20,
            "I": 10,
            "J": 16,
            "K": 10,
        }

        for coluna, largura in larguras.items():
            ws.column_dimensions[coluna].width = largura

        from openpyxl.styles import Font, PatternFill, Alignment

        for celula in ws[1]:
            celula.font = Font(bold=True, color="FFFFFF")
            celula.fill = PatternFill("solid", fgColor="172033")
            celula.alignment = Alignment(
                horizontal="center", vertical="center"
            )

        ws.row_dimensions[1].height = 28

        for linha in ws.iter_rows(min_row=2):
            for celula in linha:
                celula.alignment = Alignment(
                    vertical="center", wrap_text=True
                )

    logging.info(f"Planilha salva: {caminho}")
    return caminho


# =====================================================
# GERAR DASHBOARD HTML
# =====================================================

def gerar_dashboard():
    from html import escape
    import json as _json

    caminho = os.path.join(CONFIG["pasta"], "dashboard.html")
    agora = datetime.now().strftime("%d/%m/%Y às %H:%M")
    total = len(leads)

    sorted_leads = sorted(leads, key=lambda l: l.get("Score", 0), reverse=True)

    contagem = {"excelente": 0, "alta": 0, "moderada": 0, "baixa": 0}
    for lead in sorted_leads:
        cat = lead.get("Categoria", "baixa")
        contagem[cat] = contagem.get(cat, 0) + 1

    COR_CAT = {
        "excelente": "#10b981",
        "alta": "#6366f1",
        "moderada": "#f59e0b",
        "baixa": "#6b7280",
    }

    valores = [int(re.sub(r"[^\d]", "", lead.get("Preco", ""))) for lead in sorted_leads if re.sub(r"[^\d]", "", lead.get("Preco", ""))]
    preco_medio = sum(valores) // len(valores) if valores else 0

    cards_html = ""
    for lead in sorted_leads:
        lid = escape(str(lead["ID"]))
        titulo = escape(str(lead["Titulo"]))
        bairro = escape(str(lead["Bairro"])) if lead.get("Bairro") else "Três Corações"
        preco = escape(str(lead["Preco"])) if lead.get("Preco") else "A consultar"
        link = escape(str(lead["Link"]))
        score = lead.get("Score", 0)
        categoria = lead.get("Categoria", "baixa")
        cor = COR_CAT.get(categoria, "#6b7280")
        busca = f"{titulo} {bairro} {preco} {categoria}".lower()
        telefone = escape(str(lead.get("Telefone", "")))

        detalhes = lead.get("ScoreDetalhes", {})
        detalhes_json = escape(_json.dumps(detalhes, ensure_ascii=False)) if detalhes else "{}"

        tipo = "IMÓVEL"
        titulo_lower = titulo.lower()
        for t in ("casa", "kitnet", "loft", "apartamento", "terreno",
                   "lote", "chácara", "sobrado", "cobertura", "duplex"):
            if t in titulo_lower:
                tipo = t.upper()
                break

        tel_html = f'<div class="meta-item"><span class="meta-label">TELEFONE</span><span class="meta-val">📞 {telefone}</span></div>' if telefone else ""

        cards_html += f"""
    <article class="card"
        data-id="{lid}"
        data-link="{link}"
        data-cat="{categoria}"
        data-score="{score}"
        data-detalhes="{detalhes_json}"
        data-search="{escape(busca)}">

        <div class="card-top">
            <span class="type-tag">{tipo}</span>
            <div style="display:flex;align-items:center;gap:8px">
                <span class="score-badge" style="background:{cor}">{score} pts</span>
            </div>
        </div>

        <div class="score-bar-wrap">
            <div class="score-bar" style="width:{score}%;background:linear-gradient(90deg,{cor},{cor}88)"></div>
        </div>
        <div class="cat-row">
            <span class="cat-label" style="color:{cor}">{categoria.upper()}</span>
            <span class="card-id">{lid}</span>
        </div>

        <h3>{titulo}</h3>

        <div class="meta-grid">
            <div class="meta-item">
                <span class="meta-label">LOCALIZAÇÃO</span>
                <span class="meta-val">📍 {bairro} — MG</span>
            </div>
            <div class="meta-item">
                <span class="meta-label">VALOR</span>
                <span class="price">{preco}</span>
            </div>
            {tel_html}
        </div>

        <div class="card-actions">
            <a class="btn-primary" href="{link}" target="_blank" rel="noopener noreferrer">Ver Anúncio ↗</a>
            <button class="btn-outline" onclick="abrirAnalise(this.closest('.card'))">Análise</button>
        </div>

    </article>
"""

    html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Elevvo Hunter X — Dashboard</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{{
--bg:#06090f;--bg2:#0c1117;--card:#111827;--border:rgba(99,102,241,.15);--border-h:rgba(99,102,241,.4);
--accent:#818cf8;--accent-b:#a78bfa;--green:#34d399;--gold:#fbbf24;
--t1:#f1f5f9;--t2:#94a3b8;--t3:#64748b;
--grad:linear-gradient(135deg,#6366f1 0%,#8b5cf6 50%,#a78bfa 100%);
--grad-g:linear-gradient(135deg,#10b981,#34d399);
--r:16px;--rs:10px;
}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:'Inter',system-ui,sans-serif;background:var(--bg);color:var(--t1);min-height:100vh;-webkit-font-smoothing:antialiased}}

header{{padding:28px 7%;border-bottom:1px solid var(--border);background:var(--bg2);display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:16px}}
.brand{{display:flex;flex-direction:column}}
.brand-pre{{font-size:10px;font-weight:800;letter-spacing:5px;color:var(--t3);text-transform:uppercase}}
.brand-name{{font-size:26px;font-weight:900;background:var(--grad);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text;line-height:1.2}}
.brand-sub{{font-size:11px;color:var(--t3);letter-spacing:2px;text-transform:uppercase;font-weight:600;margin-top:2px}}
.header-meta{{text-align:right;font-size:12px;color:var(--t3)}}

.container{{max-width:1440px;margin:auto;padding:32px 7%}}

.hero{{background:linear-gradient(135deg,rgba(99,102,241,.08),rgba(139,92,246,.04));border:1px solid var(--border);border-radius:var(--r);padding:32px 36px;margin-bottom:28px}}
.hero h1{{font-size:24px;font-weight:800;margin-bottom:6px}}
.hero h1 span{{background:var(--grad);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text}}
.hero p{{color:var(--t2);font-size:13px;line-height:1.6}}

.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:14px;margin-bottom:28px}}
.stat{{background:var(--card);border:1px solid var(--border);padding:22px;border-radius:var(--r);transition:.3s}}
.stat:hover{{border-color:var(--border-h);transform:translateY(-2px);box-shadow:0 8px 30px rgba(99,102,241,.12)}}
.stat-label{{font-size:10px;color:var(--t3);font-weight:700;letter-spacing:1.5px;text-transform:uppercase}}
.stat-val{{font-size:30px;font-weight:900;margin-top:8px;line-height:1}}

.toolbar{{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-bottom:22px;flex-wrap:wrap}}
.toolbar h2{{font-size:18px;font-weight:800}}
.toolbar-right{{display:flex;gap:10px;align-items:center;flex-wrap:wrap}}
.search{{width:100%;max-width:260px;background:var(--card);border:1px solid var(--border);color:var(--t1);padding:11px 14px;border-radius:var(--rs);outline:none;font-size:13px;font-family:inherit;transition:.2s}}
.search:focus{{border-color:var(--accent)}}
.search::placeholder{{color:var(--t3)}}
.filters{{display:flex;gap:5px;flex-wrap:wrap}}
.filter-btn{{background:var(--card);border:1px solid var(--border);color:var(--t3);padding:8px 14px;border-radius:8px;font-size:11px;cursor:pointer;font-weight:700;transition:.2s;font-family:inherit;letter-spacing:.5px}}
.filter-btn:hover,.filter-btn.active{{border-color:var(--accent);color:var(--t1);background:rgba(99,102,241,.08)}}

.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:18px}}

.card{{background:var(--card);border:1px solid var(--border);padding:24px;border-radius:var(--r);transition:.3s;position:relative;overflow:hidden}}
.card::before{{content:'';position:absolute;top:0;left:0;right:0;height:3px;background:var(--grad);opacity:0;transition:.3s}}
.card:hover{{border-color:var(--border-h);transform:translateY(-3px);box-shadow:0 12px 40px rgba(99,102,241,.12)}}
.card:hover::before{{opacity:1}}

.card-top{{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}}
.type-tag{{font-size:10px;color:var(--green);background:rgba(52,211,153,.1);padding:5px 10px;border-radius:5px;font-weight:700;letter-spacing:1px}}
.score-badge{{display:inline-block;font-size:11px;color:#fff;padding:5px 12px;border-radius:16px;font-weight:800;white-space:nowrap}}
.score-bar-wrap{{width:100%;height:5px;background:rgba(255,255,255,.04);border-radius:3px;margin:10px 0 6px;overflow:hidden}}
.score-bar{{height:100%;border-radius:3px;transition:width .5s ease}}
.cat-row{{display:flex;justify-content:space-between;align-items:center;margin-bottom:4px}}
.cat-label{{font-size:10px;font-weight:700;letter-spacing:1px}}
.card-id{{font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--accent);opacity:.6}}

.card h3{{font-size:15px;font-weight:700;line-height:1.5;margin:10px 0 14px;color:var(--t1)}}

.meta-grid{{display:flex;flex-wrap:wrap;gap:14px;margin-bottom:16px;padding-top:14px;border-top:1px solid rgba(255,255,255,.04)}}
.meta-item{{display:flex;flex-direction:column;gap:3px}}
.meta-label{{font-size:9px;color:var(--t3);font-weight:700;letter-spacing:1px;text-transform:uppercase}}
.meta-val{{font-size:13px;color:var(--t1);font-weight:600}}
.price{{font-size:18px;font-weight:800;background:var(--grad-g);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text}}

.card-actions{{display:flex;gap:8px}}
.btn-primary{{flex:1;padding:11px 16px;text-align:center;background:var(--grad);color:#fff;font-size:12px;font-weight:700;text-decoration:none;border-radius:var(--rs);transition:.3s;border:none;cursor:pointer;font-family:inherit}}
.btn-primary:hover{{transform:translateY(-1px);box-shadow:0 4px 15px rgba(99,102,241,.4)}}
.btn-outline{{flex:1;padding:11px 16px;text-align:center;background:transparent;color:var(--accent);font-size:12px;font-weight:700;border:1px solid rgba(99,102,241,.3);border-radius:var(--rs);cursor:pointer;transition:.2s;font-family:inherit}}
.btn-outline:hover{{background:rgba(99,102,241,.08);border-color:var(--accent)}}

.empty{{display:none;text-align:center;padding:50px 20px;color:var(--t3);background:var(--card);border-radius:var(--r);border:1px solid var(--border)}}

.modal-overlay{{display:none;position:fixed;inset:0;background:rgba(0,0,0,.75);z-index:1000;align-items:center;justify-content:center;padding:20px;backdrop-filter:blur(8px)}}
.modal-overlay.show{{display:flex}}
.modal{{background:var(--card);border:1px solid var(--border);border-radius:var(--r);max-width:560px;width:100%;max-height:85vh;overflow-y:auto;padding:30px}}
.modal-header{{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px}}
.modal-header h2{{font-size:18px;font-weight:700}}
.modal-close{{background:none;border:none;color:var(--t3);font-size:24px;cursor:pointer;transition:.2s}}
.modal-close:hover{{color:var(--t1)}}

.criterio{{margin-bottom:12px;padding:14px;background:rgba(255,255,255,.02);border:1px solid var(--border);border-radius:var(--rs)}}
.criterio-header{{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}}
.criterio-nome{{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;color:var(--t2)}}
.criterio-pontos{{font-size:14px;font-weight:800}}
.criterio-bar{{width:100%;height:4px;background:rgba(255,255,255,.04);border-radius:2px;margin-bottom:8px;overflow:hidden}}
.criterio-fill{{height:100%;border-radius:2px}}
.motivo{{font-size:12px;padding:2px 0;color:var(--t3)}}
.motivo.pos::before{{content:"+ ";color:#34d399;font-weight:bold}}
.motivo.neg::before{{content:"- ";color:#f87171;font-weight:bold}}

footer{{text-align:center;padding:36px 20px;color:var(--t3);font-size:12px;border-top:1px solid var(--border);margin-top:50px}}
footer .fb{{font-size:14px;font-weight:800;background:var(--grad);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text;margin-bottom:6px}}

@media(max-width:640px){{
.container{{padding:20px 5%}}
header{{padding:20px 5%}}
.hero h1{{font-size:20px}}
.search{{max-width:100%}}
.grid{{grid-template-columns:1fr}}
.modal{{padding:20px}}
}}
</style>
</head>
<body>

<header>
    <div class="brand">
        <div class="brand-pre">E L E V V O</div>
        <div class="brand-name">Hunter X</div>
        <div class="brand-sub">Real Estate Intelligence</div>
    </div>
    <div class="header-meta">
        Três Corações — MG<br>
        Atualizado: {agora}
    </div>
</header>

<main class="container">
    <section class="hero">
        <h1>Painel de <span>Inteligência Imobiliária</span></h1>
        <p>Leads analisados por IA — pontuação automática por proprietário direto, competitividade de preço, qualidade e potencial comercial.</p>
    </section>

    <section class="stats">
        <div class="stat"><span class="stat-label">TOTAL LEADS</span><div class="stat-val" style="background:var(--grad);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text">{total}</div></div>
        <div class="stat"><span class="stat-label">EXCELENTES</span><div class="stat-val" style="color:#10b981">{contagem['excelente']}</div></div>
        <div class="stat"><span class="stat-label">ALTA</span><div class="stat-val" style="color:#6366f1">{contagem['alta']}</div></div>
        <div class="stat"><span class="stat-label">MODERADA</span><div class="stat-val" style="color:#f59e0b">{contagem['moderada']}</div></div>
        <div class="stat"><span class="stat-label">BAIXA</span><div class="stat-val" style="color:#6b7280">{contagem['baixa']}</div></div>
        <div class="stat"><span class="stat-label">PREÇO MÉDIO</span><div class="stat-val" style="font-size:18px;color:var(--green)">{"R$ {:,.0f}".format(preco_medio).replace(",",".") if preco_medio else "—"}</div></div>
    </section>

    <section class="toolbar">
        <h2>Leads Imobiliários</h2>
        <div class="toolbar-right">
            <div class="filters">
                <button class="filter-btn active" data-filter="todos">Todos</button>
                <button class="filter-btn" data-filter="excelente">Excelente</button>
                <button class="filter-btn" data-filter="alta">Alta</button>
                <button class="filter-btn" data-filter="moderada">Moderada</button>
                <button class="filter-btn" data-filter="baixa">Baixa</button>
            </div>
            <input type="text" class="search" id="search" placeholder="Buscar bairro, tipo...">
        </div>
    </section>

    <section class="grid" id="grid">{cards_html}</section>
    <div class="empty" id="empty"><h3>Nenhum imóvel encontrado.</h3><p>Tente outro filtro ou termo de busca.</p></div>
</main>

<div class="modal-overlay" id="modal">
    <div class="modal">
        <div class="modal-header">
            <h2 id="modal-titulo">Análise do Lead</h2>
            <button class="modal-close" onclick="fecharModal()">&times;</button>
        </div>
        <div id="modal-score-resumo"></div>
        <div id="modal-criterios"></div>
    </div>
</div>

<footer>
    <div class="fb">ELEVVO HUNTER X</div>
    <div>Sistema Inteligente de Prospecção Imobiliária</div>
    <div style="margin-top:6px">Três Corações — MG · v2.0 · {agora}</div>
</footer>

<script>
const NC={{proprietario:"Proprietário Direto",preco:"Competitividade do Preço",qualidade:"Qualidade do Anúncio",regiao:"Compatibilidade Regional",recencia:"Recência",comercial:"Potencial Comercial"}};
const CC={{proprietario:"#a78bfa",preco:"#34d399",qualidade:"#60a5fa",regiao:"#fbbf24",recencia:"#f472b6",comercial:"#22d3ee"}};

const search=document.getElementById("search");
const grid=document.getElementById("grid");
const empty=document.getElementById("empty");
let filtroAtual="todos";

function filtrar(){{
    const t=search.value.toLowerCase().trim();
    const cards=document.querySelectorAll(".card");
    let n=0;
    cards.forEach(c=>{{
        const ms=!t||c.dataset.search.includes(t);
        const mc=filtroAtual==="todos"||c.dataset.cat===filtroAtual;
        const s=ms&&mc;
        c.style.display=s?"block":"none";
        if(s)n++;
    }});
    empty.style.display=n===0?"block":"none";
}}

search.addEventListener("input",filtrar);

document.querySelectorAll(".filter-btn").forEach(btn=>{{
    btn.addEventListener("click",function(){{
        document.querySelectorAll(".filter-btn").forEach(b=>b.classList.remove("active"));
        this.classList.add("active");
        filtroAtual=this.dataset.filter;
        filtrar();
    }});
}});

function abrirAnalise(card){{
    const d=JSON.parse(card.dataset.detalhes||"{{}}");
    const sc=card.dataset.score;
    const ct=card.dataset.cat;
    const tit=card.querySelector("h3").textContent;
    document.getElementById("modal-titulo").textContent=tit;
    const cCat={{"excelente":"#10b981","alta":"#6366f1","moderada":"#f59e0b","baixa":"#6b7280"}}[ct]||"#6b7280";
    document.getElementById("modal-score-resumo").innerHTML=`
        <div style="text-align:center;margin-bottom:24px">
            <div style="display:inline-flex;align-items:center;justify-content:center;width:88px;height:88px;border-radius:50%;border:3px solid ${{cCat}};font-size:28px;font-weight:900;color:${{cCat}}">${{sc}}</div>
            <div style="margin-top:8px;font-size:12px;font-weight:700;color:${{cCat}};text-transform:uppercase;letter-spacing:1.5px">${{ct}}</div>
        </div>`;
    const cr=d.criterios||{{}};
    let h="";
    for(const[k,c] of Object.entries(cr)){{
        const nm=NC[k]||k;
        const co=CC[k]||"#818cf8";
        const pc=c.max>0?Math.round((c.pontos/c.max)*100):0;
        h+=`<div class="criterio"><div class="criterio-header"><span class="criterio-nome">${{nm}}</span><span class="criterio-pontos" style="color:${{co}}">${{c.pontos}}/${{c.max}}</span></div><div class="criterio-bar"><div class="criterio-fill" style="width:${{pc}}%;background:${{co}}"></div></div>`;
        (c.positivos||[]).forEach(m=>{{h+=`<div class="motivo pos">${{m}}</div>`}});
        (c.negativos||[]).forEach(m=>{{h+=`<div class="motivo neg">${{m}}</div>`}});
        h+=`</div>`;
    }}
    document.getElementById("modal-criterios").innerHTML=h;
    document.getElementById("modal").classList.add("show");
}}

function fecharModal(){{document.getElementById("modal").classList.remove("show")}}
document.getElementById("modal").addEventListener("click",function(e){{if(e.target===this)fecharModal()}});
</script>
</body>
</html>"""

    with open(caminho, "w", encoding="utf-8") as f:
        f.write(html)
    logging.info(f"Dashboard Elevvo salvo: {caminho}")


# =====================================================
# WHATSAPP VIA PYWHATKIT
# =====================================================

def enviar_whatsapp():
    numero = os.getenv("SEU_NUMERO", "").strip()

    if not numero:
        logging.warning(
            "SEU_NUMERO nao definido no .env - WhatsApp ignorado."
        )
        return

    if not numero.startswith("+"):
        numero = "+55" + numero

    data_hoje = datetime.now().strftime("%d/%m/%Y")
    total = len(leads)

    if total == 0:
        logging.info("Nenhum lead hoje. WhatsApp nao enviado.")
        return

    mensagem = (
        f"CACADOR TC - {data_hoje} - "
        f"{total} novos imoveis dono direto hoje"
    )

    agora = datetime.now()
    hora = agora.hour
    minuto = agora.minute + 2

    if minuto >= 60:
        hora += 1
        minuto -= 60

    if pywhatkit is None:
        logging.warning("pywhatkit não instalado - WhatsApp ignorado.")
        return

    logging.info(f"Enviando WhatsApp para {numero}...")

    try:
        pywhatkit.sendwhatmsg(
            numero,
            mensagem,
            hora,
            minuto,
            wait_time=20,
            tab_close=True,
        )
        logging.info("WhatsApp enviado com sucesso!")
    except Exception as erro:
        logging.error(f"Erro ao enviar WhatsApp: {erro}")


# =====================================================
# EXECUÇÃO PRINCIPAL
# =====================================================

def main():
    print("\n" + "=" * 55)
    print("    ELEVVO HUNTER X — REAL ESTATE INTELLIGENCE")
    print("    TRES CORACOES — MG")
    print("    Anti-corretor · Bairros · Telefone · Scoring")
    print("=" * 55 + "\n")

    try:
        buscar_anuncios()
    except Exception as erro:
        logging.exception(f"Erro geral: {erro}")
    finally:
        classificar_leads(leads)
        logging.info(f"Scoring aplicado a {len(leads)} leads.")
        salvar_planilha()
        gerar_dashboard()

    print("\n" + "=" * 55)
    print("             RELATORIO FINAL")
    print("=" * 55)
    print(f"  Anuncios encontrados:     {estatisticas['encontrados']}")
    print(f"  Leads validos:            {len(leads)}")
    print(f"  Duplicados:               {estatisticas['duplicados']}")
    print(f"  Descartados (corretor):   {estatisticas['descartados_corretor']}")
    print(f"  Descartados (bairro):     {estatisticas['descartados_bairro']}")
    print(f"  Descartados (link):       {estatisticas['descartados_link']}")
    print(f"  Erros:                    {estatisticas['erros']}")
    print(f"  Meta:                     {CONFIG['limite']} leads")
    print(f"  Resultado:                {len(leads)}/{CONFIG['limite']}")
    print(f"\n  Arquivo: {CONFIG['pasta']}/{CONFIG['arquivo']}")
    print("=" * 55)

    enviar_whatsapp()


if __name__ == "__main__":
    main()
