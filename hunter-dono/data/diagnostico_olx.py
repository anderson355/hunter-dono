"""Diagnóstico: lista TODOS os links da página OLX e a estrutura do grid."""

from playwright.sync_api import sync_playwright
from pathlib import Path

SAIDA = Path(__file__).resolve().parent

with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=False,
        args=["--disable-blink-features=AutomationControlled"],
    )
    ctx = browser.new_context(
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        locale="pt-BR",
        viewport={"width": 1366, "height": 768},
    )
    page = ctx.new_page()
    page.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    )

    url = (
        "https://www.olx.com.br/imoveis/venda/casas/"
        "estado-mg/regiao-de-varginha-e-pocos-de-caldas/tres-coracoes"
    )
    print(f"Acessando: {url}")
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
    except Exception as e:
        print(f"Timeout no goto: {e}")
    page.wait_for_timeout(10000)

    page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")
    page.wait_for_timeout(2000)
    page.evaluate("window.scrollTo(0, document.body.scrollHeight * 2 / 3)")
    page.wait_for_timeout(2000)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(1000)

    print(f"Titulo: {page.title()}")

    # Dump TODOS os links unicos
    all_links = page.evaluate("""() => {
        let links = document.querySelectorAll('a[href]');
        let result = [];
        let seen = new Set();
        for (let a of links) {
            let href = a.href || '';
            if (!href || href.startsWith('#') || seen.has(href)) continue;
            seen.add(href);
            let text = (a.innerText || '').substring(0, 80).replace(/\\n/g, ' ').trim();
            result.push(href.substring(0, 150) + ' | ' + text);
        }
        return result;
    }""")

    print(f"\n=== TODOS OS {len(all_links)} LINKS UNICOS ===")
    for link in all_links:
        print(f"  {link}")

    # Verificar se anuncios usam onclick em vez de href
    clickables = page.evaluate("""() => {
        let els = document.querySelectorAll('[onclick], [data-href], [data-url], [data-link]');
        let result = [];
        for (let el of els) {
            let tag = el.tagName;
            let onclick = el.getAttribute('onclick') || '';
            let dataHref = el.getAttribute('data-href') || '';
            let dataUrl = el.getAttribute('data-url') || '';
            let dataLink = el.getAttribute('data-link') || '';
            result.push(`${tag} onclick=${onclick.substring(0,60)} data-href=${dataHref} data-url=${dataUrl} data-link=${dataLink}`);
        }
        return result;
    }""")

    if clickables:
        print(f"\n=== {len(clickables)} ELEMENTOS COM ONCLICK/DATA-HREF ===")
        for c in clickables[:20]:
            print(f"  {c}")
    else:
        print("\nNenhum elemento com onclick/data-href/data-url encontrado")

    # Dump da estrutura profunda do grid (12 niveis)
    grid_html = page.evaluate("""() => {
        let grid = document.querySelector('[class*="grid"]');
        if (!grid) return 'Grid nao encontrado';
        return grid.innerHTML.substring(0, 8000);
    }""")

    grid_path = SAIDA / "diag_grid.txt"
    grid_path.write_text(grid_html, encoding="utf-8")
    print(f"\nGrid HTML salvo: {grid_path} ({len(grid_html)} chars)")

    # Salvar HTML completo da pagina
    full_html = page.content()
    html_path = SAIDA / "diag_pagina_completa.html"
    html_path.write_text(full_html, encoding="utf-8")
    print(f"HTML completo salvo: {html_path} ({len(full_html)} chars)")

    browser.close()
    print("\nDiagnostico concluido.")
