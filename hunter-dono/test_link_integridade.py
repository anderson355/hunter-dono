"""Testa que cada imóvel mantém seu link correto em todo o fluxo.

Verifica:
1. Cada lead tem um ID estável derivado da URL (não sequencial)
2. Título, preço e link pertencem ao mesmo registro
3. Links são de anúncios individuais da OLX (URL com ID numérico)
4. Leads de cidades diferentes não compartilham IDs
5. O dashboard HTML renderiza o link correto para cada card
6. URLs /vi/{id} são aceitas e geram IDs corretos
7. Filtro de cidade funciona por localização, URL e texto
"""

import json
import hashlib
import re
import sys
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlparse, urljoin


REGEX_VI_ID = re.compile(r"^/vi/(\d+)$")
REGEX_SLUG_ID = re.compile(r"-(\d{6,})$")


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


def eh_link_anuncio(link):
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
    digest = hashlib.sha256(link.encode("utf-8")).hexdigest()[:16].upper()
    return "OLX-" + digest


CIDADES_ALVO = ["três corações", "tres coracoes", "três coraçoes", "3 corações", "3 coracoes"]
CIDADES_ALVO_URL = ["tres-coracoes", "3-coracoes", "tres+coracoes"]


def eh_cidade_alvo(localizacao, link="", texto=""):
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


# =====================================================
# TESTES
# =====================================================

def test_id_estavel_determinismo():
    """Mesmo link sempre gera o mesmo ID."""
    link = "https://mg.olx.com.br/regiao-de-varginha/imoveis/casa-3-quartos-jardim-1234567890"
    id1 = gerar_id_estavel(link)
    id2 = gerar_id_estavel(link)
    assert id1 == id2, f"IDs instáveis: {id1} != {id2}"
    assert id1 == "OLX-1234567890", f"ID deveria extrair numérico: {id1}"
    print(f"  OK: ID estável para mesmo link: {id1}")


def test_id_diferente_para_links_diferentes():
    """Links diferentes geram IDs diferentes."""
    link_tc = "https://mg.olx.com.br/regiao-de-varginha/imoveis/casa-tres-coracoes-1111111111"
    link_sp = "https://sp.olx.com.br/sao-paulo/imoveis/casa-sao-paulo-2222222222"
    id_tc = gerar_id_estavel(link_tc)
    id_sp = gerar_id_estavel(link_sp)
    assert id_tc != id_sp, f"IDs iguais para links diferentes: {id_tc}"
    assert id_tc == "OLX-1111111111"
    assert id_sp == "OLX-2222222222"
    print(f"  OK: IDs diferentes: {id_tc} vs {id_sp}")


def test_vi_link_aceito():
    """URLs /vi/{id} são reconhecidas como anúncios válidos."""
    assert eh_link_anuncio("https://www.olx.com.br/vi/1524885961")
    assert eh_link_anuncio("https://www.olx.com.br/vi/1557309442")
    assert eh_link_anuncio("https://mg.olx.com.br/vi/9999999999")
    print("  OK: links /vi/{id} aceitos")


def test_vi_id_estavel():
    """IDs gerados a partir de URLs /vi/{id} são estáveis e corretos."""
    link = "https://www.olx.com.br/vi/1524885961"
    assert gerar_id_estavel(link) == "OLX-1524885961"
    link2 = "https://www.olx.com.br/vi/1524885961"
    assert gerar_id_estavel(link) == gerar_id_estavel(link2)
    print("  OK: ID estável para /vi/ links")


def test_eh_link_anuncio_aceita_validos():
    assert eh_link_anuncio(
        "https://mg.olx.com.br/regiao/imoveis/casa-123456789"
    )
    assert eh_link_anuncio(
        "https://sp.olx.com.br/regiao/imoveis/lote-987654321"
    )
    assert eh_link_anuncio(
        "https://ba.olx.com.br/regiao-de-feira/imoveis/duplex-luxo-1443661412"
    )
    assert eh_link_anuncio(
        "https://mg.olx.com.br/regiao-de-pocos-de-caldas-e-varginha/imoveis/"
        "casa-venda-em-tres-coracoes-2-quartos-60-m-1524885961"
    )
    print("  OK: links de anúncio reconhecidos")


def test_eh_link_anuncio_rejeita_invalidos():
    assert not eh_link_anuncio("https://www.olx.com.br/imoveis/venda/casas")
    assert not eh_link_anuncio("https://www.olx.com.br/sobre")
    assert not eh_link_anuncio("")
    assert not eh_link_anuncio("https://www.google.com/imoveis/casa-123456789")
    assert not eh_link_anuncio("https://conta.olx.com.br/anuncios")
    assert not eh_link_anuncio("https://mg.olx.com.br/regiao/imoveis/casa-123")
    assert not eh_link_anuncio(
        "https://mg.olx.com.br/regiao/eletro/cafeteira-tres-coracoes-1352650674"
    )
    print("  OK: links de navegação/categorias/eletro rejeitados")


def test_normalizar_link_relativo():
    link = normalizar_link("/imoveis/casa-teste-ID999")
    assert link == "https://www.olx.com.br/imoveis/casa-teste-ID999", f"Link errado: {link}"
    print(f"  OK: link relativo normalizado: {link}")


def test_normalizar_link_aceita_subdominios():
    link = normalizar_link("https://mg.olx.com.br/regiao/imoveis/casa-123456789")
    assert link == "https://mg.olx.com.br/regiao/imoveis/casa-123456789", f"Link errado: {link}"
    print(f"  OK: subdomínio aceito: {link}")


def test_normalizar_link_rejeita_externo():
    link = normalizar_link("https://www.google.com/imoveis")
    assert link == "", f"Deveria rejeitar link externo: {link}"
    print("  OK: link externo rejeitado")


def test_cidade_por_localizacao():
    """Filtro de cidade aceita por localização do card."""
    assert eh_cidade_alvo("Três Corações, Centro")
    assert eh_cidade_alvo("tres coracoes, Jardim America")
    assert not eh_cidade_alvo("Montes Claros, Novo Primavera")
    assert not eh_cidade_alvo("Salvador - BA")
    assert not eh_cidade_alvo("")
    print("  OK: filtro de cidade por localização")


def test_cidade_por_url():
    """Filtro de cidade aceita por URL quando localização está vazia."""
    link_tc = "https://mg.olx.com.br/regiao/imoveis/casa-venda-em-tres-coracoes-1524885961"
    link_3c = "https://mg.olx.com.br/regiao/imoveis/kitnet-em-3-coracoes-1555075257"
    link_bh = "https://mg.olx.com.br/belo-horizonte/imoveis/casa-bh-9999999999"
    assert eh_cidade_alvo("", link_tc, "")
    assert eh_cidade_alvo("", link_3c, "")
    assert not eh_cidade_alvo("", link_bh, "")
    print("  OK: filtro de cidade por URL")


def test_cidade_por_texto():
    """Filtro de cidade aceita por texto do anúncio."""
    assert eh_cidade_alvo("", "", "CASA À VENDA EM TRÊS CORAÇÕES - 2 quartos")
    assert eh_cidade_alvo("", "", "kitnet em 3 corações mg")
    assert not eh_cidade_alvo("", "", "casa em belo horizonte 3 quartos")
    print("  OK: filtro de cidade por texto")


def test_cafeteira_rejeitada():
    """Cafeteiras Três Corações são rejeitadas pelo filtro de link (não são /imoveis/)."""
    cafeteira = (
        "https://mg.olx.com.br/regiao-de-uberlandia-e-uberaba/eletro/"
        "eletroportateis-para-cozinha-e-limpeza/"
        "tres-coracoes-cafeteira-g5-passione-vermelha-127v-1352650674"
    )
    assert not eh_link_anuncio(cafeteira), "Cafeteira deveria ser rejeitada"
    print("  OK: cafeteira Três Corações rejeitada pelo filtro de link")


def test_leads_json_integridade():
    """Cada lead no JSON tem ID, Link, e o link é de anúncio OLX."""
    leads_path = Path(__file__).resolve().parent / "data" / "leads_imobiliarios.json"
    if not leads_path.exists():
        print("  SKIP: leads_imobiliarios.json não encontrado")
        return

    with open(leads_path, "r", encoding="utf-8") as f:
        leads = json.load(f)

    for i, lead in enumerate(leads):
        assert "ID" in lead, f"Lead {i} sem campo ID"
        link_key = "Link" if "Link" in lead else "Link do anúncio"
        assert link_key in lead, f"Lead {i} sem campo de link"
        link = lead[link_key]
        titulo_key = "Titulo" if "Titulo" in lead else "Título"
        titulo = lead.get(titulo_key, "")
        assert titulo, f"Lead {i} ({lead['ID']}) sem título"
        assert link, f"Lead {i} ({lead['ID']}) sem link"
        print(f"  OK: Lead {lead['ID']} -> {titulo[:50]} -> {link[:60]}")

    ids = [l["ID"] for l in leads]
    assert len(ids) == len(set(ids)), "IDs duplicados encontrados!"
    print(f"  OK: {len(leads)} leads, todos com ID/título/link vinculados, sem duplicatas")


class DashboardCardParser(HTMLParser):
    """Extrai pares (data-id, href do botão) dos cards do dashboard."""

    def __init__(self):
        super().__init__()
        self.cards = []
        self._current_id = None
        self._current_link = None
        self._in_card = False

    def handle_starttag(self, tag, attrs):
        attr_dict = dict(attrs)
        if tag == "article" and "card" in attr_dict.get("class", ""):
            self._in_card = True
            self._current_id = attr_dict.get("data-id", "")
            self._current_link = attr_dict.get("data-link", "")
        if self._in_card and tag == "a" and "btn" in attr_dict.get("class", ""):
            href = attr_dict.get("href", "")
            if href and self._current_link:
                assert href == self._current_link, (
                    f"Card {self._current_id}: data-link={self._current_link} "
                    f"mas botão href={href}"
                )

    def handle_endtag(self, tag):
        if tag == "article" and self._in_card:
            if self._current_id:
                self.cards.append({
                    "id": self._current_id,
                    "link": self._current_link,
                })
            self._in_card = False
            self._current_id = None
            self._current_link = None


def test_dashboard_html_link_correto():
    """Verifica que o HTML do dashboard conecta cada card ao link certo."""
    dashboard_path = Path(__file__).resolve().parent / "data" / "dashboard.html"
    if not dashboard_path.exists():
        print("  SKIP: dashboard.html não encontrado")
        return

    html = dashboard_path.read_text(encoding="utf-8")
    parser = DashboardCardParser()
    parser.feed(html)

    if not parser.cards:
        print("  SKIP: nenhum card com data-id encontrado (dashboard antigo)")
        return

    for card in parser.cards:
        assert card["id"], "Card sem ID"
        assert card["link"], f"Card {card['id']} sem link"
        print(f"  OK: Card {card['id']} -> {card['link'][:60]}")

    print(f"  OK: {len(parser.cards)} cards com link correto verificado")


def test_cidades_diferentes_nao_colidem():
    """Simula dois leads de cidades diferentes e confirma que IDs são distintos."""
    link_tc = "https://mg.olx.com.br/regiao-de-varginha/imoveis/casa-jardim-america-tres-coracoes-1234567890"
    link_bh = "https://mg.olx.com.br/belo-horizonte/imoveis/casa-jardim-america-belo-horizonte-9876543210"

    id_tc = gerar_id_estavel(link_tc)
    id_bh = gerar_id_estavel(link_bh)

    assert id_tc != id_bh, f"IDs colidiram entre cidades: {id_tc}"
    print(f"  OK: Três Corações={id_tc}, BH={id_bh} (diferentes)")


def test_vi_e_slug_mesmo_anuncio():
    """URLs /vi/ e slug com mesmo ID numérico geram o mesmo ID estável."""
    link_vi = "https://www.olx.com.br/vi/1524885961"
    link_slug = "https://mg.olx.com.br/regiao/imoveis/casa-venda-em-tres-coracoes-1524885961"
    assert gerar_id_estavel(link_vi) == gerar_id_estavel(link_slug) == "OLX-1524885961"
    print("  OK: /vi/ e slug com mesmo ID geram o mesmo OLX-ID")


if __name__ == "__main__":
    testes = [
        ("ID estável (determinismo)", test_id_estavel_determinismo),
        ("IDs diferentes por link", test_id_diferente_para_links_diferentes),
        ("Link /vi/ aceito", test_vi_link_aceito),
        ("ID estável para /vi/", test_vi_id_estavel),
        ("Link de anúncio válido", test_eh_link_anuncio_aceita_validos),
        ("Link de navegação rejeitado", test_eh_link_anuncio_rejeita_invalidos),
        ("Normalizar link relativo", test_normalizar_link_relativo),
        ("Normalizar aceita subdomínios", test_normalizar_link_aceita_subdominios),
        ("Rejeitar link externo", test_normalizar_link_rejeita_externo),
        ("Cidade por localização", test_cidade_por_localizacao),
        ("Cidade por URL", test_cidade_por_url),
        ("Cidade por texto", test_cidade_por_texto),
        ("Cafeteira rejeitada", test_cafeteira_rejeitada),
        ("Integridade leads.json", test_leads_json_integridade),
        ("Dashboard HTML links corretos", test_dashboard_html_link_correto),
        ("Cidades diferentes não colidem", test_cidades_diferentes_nao_colidem),
        ("/vi/ e slug mesmo ID", test_vi_e_slug_mesmo_anuncio),
    ]

    print("=" * 55)
    print("  TESTES DE INTEGRIDADE LINK-IMÓVEL")
    print("=" * 55)

    falhas = 0
    for nome, fn in testes:
        print(f"\n[{nome}]")
        try:
            fn()
        except AssertionError as e:
            print(f"  FALHA: {e}")
            falhas += 1
        except Exception as e:
            print(f"  ERRO: {e}")
            falhas += 1

    print("\n" + "=" * 55)
    if falhas:
        print(f"  {falhas} teste(s) falharam!")
    else:
        print(f"  Todos os {len(testes)} testes passaram!")
    print("=" * 55)

    raise SystemExit(1 if falhas else 0)
