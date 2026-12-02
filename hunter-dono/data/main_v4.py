
import os
import re
import time
import logging
import pandas as pd

from datetime import datetime
from urllib.parse import urljoin, urlparse
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# =====================================================
# ROBO PRO V2 - PROSPECÇÃO IMOBILIÁRIA
# Local: Três Corações - MG
# Fonte: OLX
# =====================================================

CONFIG = {
    "cidade": "Tres Coracoes",
    "limite": 20,
    "preco_maximo": 500000,
    "pasta": "data",
    "arquivo": "leads_imobiliarios.xlsx",
    "headless": True,
    "paginas": 3,
    "pausa": 2
}

os.makedirs(CONFIG["pasta"], exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%H:%M:%S"
)

URL_BASE = (
    "https://www.olx.com.br/imoveis/"
    "casas/estado-mg/tres-coracoes"
)

COLUNAS = [
    "Título",
    "Preço",
    "Bairro",
    "Cidade",
    "Link",
    "Tipo de anunciante",
    "Telefone",
    "Data da coleta",
    "Status",
    "Observações"
]

leads = []
links_processados = set()

estatisticas = {
    "encontrados": 0,
    "validos": 0,
    "duplicados": 0,
    "descartados": 0,
    "erros": 0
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

    if parsed.netloc not in (
        "www.olx.com.br",
        "olx.com.br"
    ):
        return ""

    path = parsed.path.rstrip("/")
    if not path:
        return ""

    return parsed.scheme + "://" + parsed.netloc + path


def eh_link_anuncio(link):
    if not link:
        return False
    parsed = urlparse(link)
    return "/d/" in parsed.path


def gerar_id_estavel(link):
    slug = urlparse(link).path.rstrip("/").rsplit("/", 1)[-1]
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

    encontrados = re.findall(
        r"R\$\s?[\d.]+(?:,\d{2})?",
        texto
    )

    return encontrados[0] if encontrados else "A consultar"


def extrair_bairro(texto):
    if not texto:
        return "Não identificado"

    linhas = [
        limpar_texto(x)
        for x in texto.split("\n")
        if limpar_texto(x)
    ]

    for linha in linhas:
        if any(
            palavra in linha.lower()
            for palavra in [
                "centro",
                "jardim",
                "vila",
                "bairro",
                "parque",
                "residencial"
            ]
        ):
            return linha[:100]

    return "Não identificado"


def identificar_anunciante(texto):
    """
    Não presume que o anunciante seja proprietário.
    Só classifica quando há evidência textual.
    """

    texto = texto.lower()

    if "profissional" in texto:
        return "Profissional"

    if "particular" in texto:
        return "Particular"

    return "Não identificado"


def validar_preco(preco):
    if preco == "A consultar":
        return True

    numeros = re.sub(r"[^\d]", "", preco)

    try:
        valor = int(numeros)

        return valor <= CONFIG["preco_maximo"]

    except ValueError:
        return True


# =====================================================
# EXTRAÇÃO DE ANÚNCIOS
# =====================================================

def extrair_cards(page):

    seletores = [
        'a[data-ds-component="DS-NewAdCard-Link"]',
        '[data-ds-component="DS-NewAdCard"] a[href*="/d/"]',
        'section[data-ds-component="DS-AdCard"] a[href*="/d/"]',
        '#ad-list a[href*="/d/"]',
        '[class*="adCard"] a[href*="/d/"]',
        '[class*="ad-card"] a[href*="/d/"]',
    ]

    for seletor in seletores:

        try:
            cards = page.locator(seletor)

            quantidade = cards.count()

            if quantidade > 0:
                logging.info(
                    f"Seletor encontrado: {seletor} | "
                    f"{quantidade} elementos"
                )

                return cards

        except Exception:
            continue

    return None


def processar_anuncio(card):

    try:
        link_original = card.get_attribute("href")

        link = normalizar_link(link_original)

        if not link:
            return None

        if not eh_link_anuncio(link):
            estatisticas["descartados"] += 1
            return None

        if link in links_processados:
            estatisticas["duplicados"] += 1
            return None

        links_processados.add(link)

        texto = limpar_texto(card.inner_text(timeout=5000))

        if len(texto) < 10:
            return None

        titulo = texto[:180]

        preco = extrair_preco(texto)

        bairro = extrair_bairro(texto)

        if not validar_preco(preco):
            estatisticas["descartados"] += 1
            return None

        anunciante = identificar_anunciante(texto)
        lead_id = gerar_id_estavel(link)

        lead = {
            "ID": lead_id,
            "Título": titulo,
            "Preço": preco,
            "Bairro": bairro,
            "Cidade": "Três Corações - MG",
            "Link": link,
            "Tipo de anunciante": anunciante,
            "Telefone": "",
            "Data da coleta": datetime.now().strftime(
                "%d/%m/%Y %H:%M"
            ),
            "Status": "Novo",
            "Observações": (
                "Anúncio coletado. "
                "Confirmar proprietário antes do contato."
            )
        }

        return lead

    except Exception as erro:

        estatisticas["erros"] += 1

        logging.warning(
            f"Erro ao processar anúncio: {erro}"
        )

        return None


# =====================================================
# BUSCA NA OLX
# =====================================================

def buscar_anuncios():

    logging.info("Iniciando navegador...")

    with sync_playwright() as p:

        browser = p.chromium.launch(
            headless=CONFIG["headless"]
        )

        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="pt-BR"
        )

        page = context.new_page()

        try:

            for numero_pagina in range(
                1,
                CONFIG["paginas"] + 1
            ):

                if len(leads) >= CONFIG["limite"]:
                    break

                url = (
                    f"{URL_BASE}"
                    f"?o={numero_pagina}"
                    f"&pe={CONFIG['preco_maximo']}"
                    f"&q=casa"
                )

                logging.info(
                    f"Acessando página {numero_pagina}..."
                )

                try:

                    resposta = page.goto(
                        url,
                        wait_until="domcontentloaded",
                        timeout=60000
                    )

                    if resposta and resposta.status >= 400:

                        logging.warning(
                            f"OLX retornou HTTP {resposta.status}"
                        )

                        continue

                    page.wait_for_timeout(4000)

                    cards = extrair_cards(page)

                    if cards is None:
                        logging.warning(
                            "Nenhum card encontrado nesta página."
                        )
                        continue

                    quantidade = cards.count()

                    estatisticas["encontrados"] += quantidade

                    logging.info(
                        f"{quantidade} anúncios encontrados."
                    )

                    for indice in range(quantidade):

                        if len(leads) >= CONFIG["limite"]:
                            break

                        card = cards.nth(indice)

                        lead = processar_anuncio(card)

                        if lead:

                            leads.append(lead)

                            estatisticas["validos"] += 1

                            logging.info(
                                f"Lead {len(leads)}: "
                                f"{lead['Título'][:65]}"
                            )

                    time.sleep(CONFIG["pausa"])

                except PlaywrightTimeoutError:

                    logging.warning(
                        "Tempo limite ao carregar a página."
                    )

                except Exception as erro:

                    estatisticas["erros"] += 1

                    logging.error(str(erro))

        finally:

            browser.close()


# =====================================================
# EXPORTAÇÃO EXCEL
# =====================================================

def salvar_planilha():

    caminho = os.path.join(
        CONFIG["pasta"],
        CONFIG["arquivo"]
    )

    df = pd.DataFrame(leads, columns=COLUNAS)

    if not df.empty:

        df = df.drop_duplicates(
            subset=["Link"]
        )

    with pd.ExcelWriter(
        caminho,
        engine="openpyxl"
    ) as writer:

        df.to_excel(
            writer,
            index=False,
            sheet_name="Leads"
        )

        ws = writer.sheets["Leads"]

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        larguras = {
            "A": 45,
            "B": 18,
            "C": 25,
            "D": 25,
            "E": 65,
            "F": 23,
            "G": 18,
            "H": 22,
            "I": 18,
            "J": 55
        }

        for coluna, largura in larguras.items():

            ws.column_dimensions[coluna].width = largura

        from openpyxl.styles import (
            Font,
            PatternFill,
            Alignment
        )

        for celula in ws[1]:

            celula.font = Font(
                bold=True,
                color="FFFFFF"
            )

            celula.fill = PatternFill(
                "solid",
                fgColor="172033"
            )

            celula.alignment = Alignment(
                horizontal="center",
                vertical="center"
            )

        ws.row_dimensions[1].height = 28

        for linha in ws.iter_rows(min_row=2):

            for celula in linha:

                celula.alignment = Alignment(
                    vertical="center",
                    wrap_text=True
                )

    logging.info(
        f"Planilha salva em: {caminho}"
    )


# =====================================================
# EXECUÇÃO
# =====================================================

def main():

    print("\n" + "=" * 55)
    print("       ROBO PRO V2 - HUNTER IMÓVEIS")
    print("       TRÊS CORAÇÕES - MG")
    print("=" * 55 + "\n")

    try:

        buscar_anuncios()

    except Exception as erro:

        logging.exception(
            f"Erro geral: {erro}"
        )

    finally:

        salvar_planilha()

    print("\n" + "=" * 55)
    print("             RELATÓRIO FINAL")
    print("=" * 55)

    print(
        f"Anúncios encontrados: "
        f"{estatisticas['encontrados']}"
    )

    print(
        f"Leads válidos: "
        f"{len(leads)}"
    )

    print(
        f"Duplicados: "
        f"{estatisticas['duplicados']}"
    )

    print(
        f"Descartados: "
        f"{estatisticas['descartados']}"
    )

    print(
        f"Erros: "
        f"{estatisticas['erros']}"
    )

    print(
        f"Meta: {CONFIG['limite']} leads"
    )

    print(
        f"Resultado: {len(leads)}/{CONFIG['limite']}"
    )

    print(
        f"\nArquivo: "
        f"{CONFIG['pasta']}/{CONFIG['arquivo']}"
    )

    print("=" * 55)


if __name__ == "__main__":
    main()
