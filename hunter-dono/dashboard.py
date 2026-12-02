import streamlit as st
import json
import os
import re
import sys
import hashlib
import plotly.graph_objects as go
import cloudscraper
from bs4 import BeautifulSoup
from datetime import datetime
from urllib.parse import urlparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "data"))
from lead_scoring import classificar_leads, pontuar_lead

# =============================================================
# CONFIG
# =============================================================

LEADS_FILE = "data/leads.json"
STATUS_FILE = "data/lead_status.json"
LEADS_PER_PAGE = 12

PIPELINE_STAGES = ["NOVO", "EM CONTATO", "NEGOCIANDO", "FECHADO"]
STAGE_COLORS = {
    "NOVO": "#818cf8",
    "EM CONTATO": "#f59e0b",
    "NEGOCIANDO": "#3b82f6",
    "FECHADO": "#10b981",
}
CAT_COLORS = {
    "excelente": "#10b981",
    "alta": "#6366f1",
    "moderada": "#f59e0b",
    "baixa": "#6b7280",
}

st.set_page_config(
    page_title="Elevvo Hunter X",
    layout="wide",
    page_icon="🏠",
    initial_sidebar_state="expanded",
)

# =============================================================
# CSS — ELEVVO DARK THEME (single injection)
# =============================================================

st.markdown("""<style>
:root{--bg:#06090f;--bg2:#0c1117;--card:#111827;--border:rgba(99,102,241,.15);--accent:#818cf8;--green:#34d399;--t1:#f1f5f9;--t2:#94a3b8;--t3:#64748b}
section[data-testid="stSidebar"]{background:#0c1117!important;border-right:1px solid rgba(99,102,241,.15)!important}
.block-container{padding-top:1.5rem!important}
div[data-testid="stMetric"]{background:#111827;border:1px solid rgba(99,102,241,.15);border-radius:12px;padding:16px 20px}
div[data-testid="stMetric"] label{color:#64748b!important;font-weight:700!important;letter-spacing:1px;text-transform:uppercase;font-size:11px!important}
div[data-testid="stMetric"] [data-testid="stMetricValue"]{font-weight:900!important}
.sb{display:inline-block;padding:4px 12px;border-radius:12px;font-size:12px;font-weight:800;color:#fff}
.ct{display:inline-block;padding:3px 10px;border-radius:6px;font-size:10px;font-weight:700;letter-spacing:1px;text-transform:uppercase;color:#fff}
.tt{display:inline-block;padding:3px 8px;border-radius:4px;font-size:10px;font-weight:700;letter-spacing:.5px;color:#34d399;background:rgba(52,211,153,.1)}
.pt{font-size:20px;font-weight:800;background:linear-gradient(135deg,#10b981,#34d399);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text}
.stg{display:inline-block;padding:4px 12px;border-radius:8px;font-size:11px;font-weight:700;color:#fff}
.bh{text-align:center;padding:8px 0 16px}
.bp{font-size:9px;font-weight:800;letter-spacing:5px;color:#64748b;text-transform:uppercase}
.bn{font-size:24px;font-weight:900;background:linear-gradient(135deg,#6366f1,#8b5cf6,#a78bfa);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text}
.bs{font-size:10px;color:#64748b;letter-spacing:2px;text-transform:uppercase;font-weight:600}
.bar{width:100%;height:6px;background:rgba(255,255,255,.04);border-radius:3px;overflow:hidden;margin:6px 0}
.fill{height:100%;border-radius:3px}
.stButton>button{font-weight:700!important;border-radius:10px!important}
div[data-testid="stExpander"]{background:#111827!important;border:1px solid rgba(99,102,241,.15)!important;border-radius:12px!important}
.hero{background:linear-gradient(135deg,rgba(99,102,241,.08),rgba(139,92,246,.04));border:1px solid rgba(99,102,241,.15);border-radius:14px;padding:20px 24px;margin-bottom:20px}
</style>""", unsafe_allow_html=True)


# =============================================================
# CACHED DATA HELPERS
# =============================================================

@st.cache_data(ttl=5)
def _load_json(path):
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_leads():
    data = _load_json(LEADS_FILE)
    return data if isinstance(data, list) else []


def load_status():
    data = _load_json(STATUS_FILE)
    return data if isinstance(data, dict) else {}


def save_leads(leads):
    os.makedirs("data", exist_ok=True)
    with open(LEADS_FILE, "w", encoding="utf-8") as f:
        json.dump(leads, f, ensure_ascii=False, indent=2)
    _load_json.clear()


def save_status(status):
    os.makedirs("data", exist_ok=True)
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)
    _load_json.clear()


def get_lead_status(lead_id, status_data):
    return status_data.get(lead_id, {}).get("status", "NOVO")


def set_lead_status(lead_id, new_status, status_data):
    if lead_id not in status_data:
        status_data[lead_id] = {}
    status_data[lead_id]["status"] = new_status
    status_data[lead_id]["last_update"] = datetime.now().isoformat()
    save_status(status_data)


def register_contact(lead_id, status_data):
    if lead_id not in status_data:
        status_data[lead_id] = {"status": "NOVO"}
    status_data[lead_id]["contacts"] = status_data[lead_id].get("contacts", 0) + 1
    status_data[lead_id]["last_contact"] = datetime.now().isoformat()
    if status_data[lead_id].get("status") == "NOVO":
        status_data[lead_id]["status"] = "EM CONTATO"
        status_data[lead_id]["last_update"] = datetime.now().isoformat()
    save_status(status_data)


_RE_NON_DIGIT = re.compile(r"[^\d]")

def extrair_valor(preco_str):
    if not preco_str:
        return 0
    nums = _RE_NON_DIGIT.sub("", preco_str)
    return int(nums) if nums else 0


_TIPOS_MAP = [
    ("apartamento", "APARTAMENTO"), ("casa", "CASA"), ("terreno", "TERRENO"),
    ("lote", "LOTE"), ("kitnet", "KITNET"), ("loft", "LOFT"),
    ("sobrado", "SOBRADO"), ("cobertura", "COBERTURA"), ("duplex", "DUPLEX"),
    ("chácara", "CHÁCARA"), ("chacara", "CHÁCARA"),
]

def detectar_tipo(titulo):
    t = titulo.lower()
    for key, label in _TIPOS_MAP:
        if key in t:
            return label
    return "IMÓVEL"


def gerar_id_estavel(link):
    slug = urlparse(link).path.rstrip("/").rsplit("/", 1)[-1]
    if slug:
        safe = re.sub(r"[^A-Za-z0-9_-]", "", slug)[:40]
        if safe:
            return "OLX-" + safe
    return "OLX-" + hashlib.sha256(link.encode()).hexdigest()[:16].upper()


# =============================================================
# SCRAPER
# =============================================================

def buscar_olx():
    scraper = cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows"})
    url = "https://www.olx.com.br/imoveis/venda/estado-mg/regiao-de-varginha-e-pocos-de-caldas/tres-coracoes"
    resp = scraper.get(url, timeout=20)
    soup = BeautifulSoup(resp.text, "html.parser")

    leads, vistos = [], set()
    agora = datetime.now()
    data_str = agora.strftime("%d/%m/%Y %H:%M")
    iso_str = agora.isoformat()

    for card in soup.select('[data-testid="ad-card"]'):
        try:
            a = card.find("a", href=True)
            if not a:
                continue
            link = a["href"]
            if link.startswith("/"):
                link = "https://www.olx.com.br" + link
            if not urlparse(link).netloc.endswith("olx.com.br") or link in vistos:
                continue
            vistos.add(link)

            texto = card.get_text(" ", strip=True)
            m = re.search(r"R\$\s?[\d\.\,]{4,}", texto)
            if not m:
                continue
            preco = m.group(0)
            valor = int(_RE_NON_DIGIT.sub("", preco))
            if valor < 30000 or valor > 5000000:
                continue

            imagem = ""
            img = card.find("img")
            if img:
                for attr in ("src", "data-src", "srcset"):
                    v = img.get(attr) or ""
                    if "http" in v:
                        imagem = v.split(" ")[0].split(",")[0]
                        break

            h2 = card.find("h2")
            titulo = h2.get_text(strip=True) if h2 else "Imóvel em Três Corações"

            bairro = ""
            p = card.find("p")
            if p:
                loc = p.get_text(strip=True)
                if "," in loc:
                    bairro = loc.split(",")[-1].strip()
                elif loc:
                    bairro = loc.strip()
            if not bairro:
                bm = re.search(r"(?:bairro|em)\s+([A-Za-zÀ-ú\s]+)", texto, re.I)
                bairro = bm.group(1).strip()[:30] if bm else "Três Corações"

            leads.append({
                "ID": gerar_id_estavel(link), "Titulo": titulo, "Preco": preco,
                "Valor": valor, "Link": link, "Imagem": imagem, "Bairro": bairro,
                "Cidade": "Três Corações", "Descricao": "", "Fonte": "OLX",
                "Data": data_str, "DataCaptura": iso_str,
            })
        except Exception:
            continue

    classificar_leads(leads)
    return leads


# =============================================================
# PREPARE DATA (once per rerun, in-memory)
# =============================================================

@st.cache_data(ttl=5)
def prepare_leads():
    raw = load_leads()
    status = load_status()
    for lead in raw:
        if "Score" not in lead:
            r = pontuar_lead(lead)
            lead["Score"] = r["score"]
            lead["Categoria"] = r["categoria"]
            lead["ScoreDetalhes"] = r
            lead["ScoreVersao"] = r["versao"]
        lead["_status"] = get_lead_status(lead["ID"], status)
        lead["_tipo"] = detectar_tipo(lead.get("Titulo", ""))
        lead["_valor"] = extrair_valor(lead.get("Preco", ""))
        lead["_contacts"] = status.get(lead["ID"], {}).get("contacts", 0)
    return raw, status


leads, status_data = prepare_leads()

# =============================================================
# SIDEBAR
# =============================================================

with st.sidebar:
    st.markdown('<div class="bh"><div class="bp">E L E V V O</div><div class="bn">Hunter X</div><div class="bs">Real Estate Intelligence</div></div>', unsafe_allow_html=True)
    st.markdown("---")
    st.caption(f"Três Corações — MG  ·  {datetime.now().strftime('%d/%m %H:%M')}")
    st.markdown("---")

    page = st.radio("Nav", ["Dashboard", "Pipeline", "Analytics"], label_visibility="collapsed")
    st.markdown("---")

    if st.button("🔄 BUSCAR IMÓVEIS", width="stretch", type="primary"):
        with st.spinner("Varrendo OLX..."):
            try:
                novos = buscar_olx()
                existentes = load_leads()
                ids_ex = {l["ID"] for l in existentes}
                add = 0
                for lead in novos:
                    if lead["ID"] not in ids_ex:
                        existentes.append(lead)
                        add += 1
                save_leads(existentes)
                prepare_leads.clear()
                st.success(f"{len(novos)} encontrados, {add} novos!")
                st.rerun()
            except Exception as e:
                st.error(f"Erro: {e}")

    st.markdown("---")
    st.metric("Total de Leads", len(leads))


# =============================================================
# DASHBOARD
# =============================================================

if page == "Dashboard":
    st.markdown('<div class="hero"><h2 style="margin:0 0 4px;font-weight:800">Painel de <span style="background:linear-gradient(135deg,#6366f1,#8b5cf6,#a78bfa);-webkit-background-clip:text;-webkit-text-fill-color:transparent">Inteligência Imobiliária</span></h2><p style="color:#94a3b8;font-size:13px;margin:0">Leads analisados por IA — pontuação automática por proprietário, preço e potencial comercial.</p></div>', unsafe_allow_html=True)

    if not leads:
        st.info("Nenhum lead. Use **BUSCAR IMÓVEIS** na lateral.")
        st.stop()

    # KPIs
    total = len(leads)
    vals = [l["_valor"] for l in leads if l["_valor"] > 0]
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total", total)
    c2.metric("Excelentes", sum(1 for l in leads if l.get("Categoria") == "excelente"))
    c3.metric("Alta", sum(1 for l in leads if l.get("Categoria") == "alta"))
    c4.metric("Score Médio", f"{sum(l.get('Score',0) for l in leads)//total}pts")
    c5.metric("Preço Médio", f"R$ {sum(vals)//len(vals):,.0f}".replace(",", ".") if vals else "—")

    st.markdown("---")

    # Filters
    fc1, fc2, fc3, fc4 = st.columns(4)
    cat_f = fc1.selectbox("Categoria", ["Todas", "excelente", "alta", "moderada", "baixa"])
    tipo_f = fc2.selectbox("Tipo", ["Todos"] + sorted({l["_tipo"] for l in leads}))
    stat_f = fc3.selectbox("Status", ["Todos"] + PIPELINE_STAGES)
    busca = fc4.text_input("Buscar", placeholder="Bairro, título...")

    fil = leads
    if cat_f != "Todas":
        fil = [l for l in fil if l.get("Categoria") == cat_f]
    if tipo_f != "Todos":
        fil = [l for l in fil if l["_tipo"] == tipo_f]
    if stat_f != "Todos":
        fil = [l for l in fil if l["_status"] == stat_f]
    if busca:
        bl = busca.lower()
        fil = [l for l in fil if bl in (l.get("Titulo","")+" "+l.get("Bairro","")).lower()]

    fil.sort(key=lambda x: x.get("Score", 0), reverse=True)

    # Pagination
    total_fil = len(fil)
    if "dash_page" not in st.session_state:
        st.session_state.dash_page = 0
    max_page = max(0, (total_fil - 1) // LEADS_PER_PAGE)
    st.session_state.dash_page = min(st.session_state.dash_page, max_page)

    start = st.session_state.dash_page * LEADS_PER_PAGE
    page_leads = fil[start:start + LEADS_PER_PAGE]

    st.caption(f"Exibindo {start+1}–{min(start+LEADS_PER_PAGE, total_fil)} de {total_fil}")

    # Render cards (batch HTML for speed)
    for lead in page_leads:
        cat = lead.get("Categoria", "baixa")
        cc = CAT_COLORS.get(cat, "#6b7280")
        sc = lead.get("Score", 0)
        st_lead = lead["_status"]
        stc = STAGE_COLORS.get(st_lead, "#818cf8")

        with st.container(border=True):
            st.markdown(
                f'<span class="tt">{lead["_tipo"]}</span> '
                f'<span class="ct" style="background:{cc}">{cat.upper()}</span> '
                f'<span class="stg" style="background:{stc}">{st_lead}</span>'
                f'<span class="sb" style="background:{cc};float:right">{sc} pts</span>'
                f'<div class="bar"><div class="fill" style="width:{sc}%;background:linear-gradient(90deg,{cc},{cc}88)"></div></div>',
                unsafe_allow_html=True,
            )

            ci, cx = st.columns([1, 3])
            with ci:
                img = lead.get("Imagem", "")
                if img:
                    st.image(img, width="stretch")
            with cx:
                st.markdown(f"**{lead.get('Titulo','')}**")
                st.markdown(f'<span class="pt">{lead.get("Preco","A consultar")}</span>', unsafe_allow_html=True)
                info = f"📍 {lead.get('Bairro','Três Corações')} — MG"
                tel = lead.get("Telefone", "")
                if tel:
                    info += f"  ·  📞 {tel}"
                st.caption(info)

            a1, a2, a3 = st.columns([2, 2, 1])
            with a1:
                st.link_button("Ver Anúncio ↗", lead.get("Link", "#"), width="stretch")
            with a2:
                ns = st.selectbox(
                    "s", PIPELINE_STAGES,
                    index=PIPELINE_STAGES.index(st_lead) if st_lead in PIPELINE_STAGES else 0,
                    key=f"s_{lead['ID']}", label_visibility="collapsed",
                )
                if ns != st_lead:
                    set_lead_status(lead["ID"], ns, status_data)
                    prepare_leads.clear()
                    st.rerun()
            with a3:
                if st.button("📞", key=f"c_{lead['ID']}", help="Registrar contato", width="stretch"):
                    register_contact(lead["ID"], status_data)
                    prepare_leads.clear()
                    st.rerun()

            det = lead.get("ScoreDetalhes", {})
            crit = det.get("criterios", {}) if isinstance(det, dict) else {}
            if crit:
                with st.expander("Análise do score"):
                    NM = {"proprietario":"Proprietário Direto","preco":"Preço","qualidade":"Qualidade","regiao":"Região","recencia":"Recência","comercial":"Comercial"}
                    for k, c in crit.items():
                        p, mx = c.get("pontos",0), c.get("max",1)
                        st.markdown(f"**{NM.get(k,k)}** — {p}/{mx}")
                        st.progress(p / mx if mx > 0 else 0)

    # Pagination controls
    if total_fil > LEADS_PER_PAGE:
        p1, p2, p3 = st.columns([1, 2, 1])
        with p1:
            if st.button("← Anterior", disabled=st.session_state.dash_page == 0):
                st.session_state.dash_page -= 1
                st.rerun()
        with p2:
            st.caption(f"Página {st.session_state.dash_page + 1} de {max_page + 1}")
        with p3:
            if st.button("Próxima →", disabled=st.session_state.dash_page >= max_page):
                st.session_state.dash_page += 1
                st.rerun()


# =============================================================
# PIPELINE
# =============================================================

elif page == "Pipeline":
    st.markdown('<div class="hero"><h2 style="margin:0 0 4px;font-weight:800">Pipeline de <span style="background:linear-gradient(135deg,#6366f1,#8b5cf6,#a78bfa);-webkit-background-clip:text;-webkit-text-fill-color:transparent">Negociação</span></h2><p style="color:#94a3b8;font-size:13px;margin:0">Acompanhe cada lead do primeiro contato ao fechamento.</p></div>', unsafe_allow_html=True)

    if not leads:
        st.info("Nenhum lead.")
        st.stop()

    # Stage KPIs
    cols = st.columns(len(PIPELINE_STAGES))
    for i, stage in enumerate(PIPELINE_STAGES):
        cnt = sum(1 for l in leads if l["_status"] == stage)
        cor = STAGE_COLORS[stage]
        cols[i].markdown(
            f'<div style="text-align:center;padding:12px;background:#111827;border:1px solid rgba(99,102,241,.15);border-radius:12px">'
            f'<div style="font-size:10px;color:#64748b;font-weight:700;letter-spacing:1px;text-transform:uppercase">{stage}</div>'
            f'<div style="font-size:28px;font-weight:900;color:{cor};margin-top:4px">{cnt}</div></div>',
            unsafe_allow_html=True,
        )

    st.markdown("---")

    cols = st.columns(len(PIPELINE_STAGES))
    for i, stage in enumerate(PIPELINE_STAGES):
        with cols[i]:
            cor = STAGE_COLORS[stage]
            st.markdown(f"<h4 style='color:{cor};text-align:center'>{stage}</h4>", unsafe_allow_html=True)

            sl = sorted([l for l in leads if l["_status"] == stage], key=lambda x: x.get("Score",0), reverse=True)
            for lead in sl:
                cc = CAT_COLORS.get(lead.get("Categoria","baixa"), "#6b7280")
                with st.container(border=True):
                    st.markdown(f"<span class='sb' style='background:{cc}'>{lead.get('Score',0)} pts</span>", unsafe_allow_html=True)
                    st.markdown(f"**{lead.get('Titulo','')[:45]}**")
                    st.caption(f"{lead.get('Preco','?')} · {lead.get('Bairro','')}")
                    ns = st.selectbox("→", PIPELINE_STAGES, index=PIPELINE_STAGES.index(stage), key=f"p_{lead['ID']}", label_visibility="collapsed")
                    if ns != stage:
                        set_lead_status(lead["ID"], ns, status_data)
                        prepare_leads.clear()
                        st.rerun()

            if not sl:
                st.caption("—")


# =============================================================
# ANALYTICS
# =============================================================

elif page == "Analytics":
    st.markdown('<div class="hero"><h2 style="margin:0 0 4px;font-weight:800">Analytics <span style="background:linear-gradient(135deg,#6366f1,#8b5cf6,#a78bfa);-webkit-background-clip:text;-webkit-text-fill-color:transparent">Imobiliário</span></h2><p style="color:#94a3b8;font-size:13px;margin:0">Distribuição por categoria, tipo, faixa de preço e bairro.</p></div>', unsafe_allow_html=True)

    if not leads:
        st.info("Nenhum lead.")
        st.stop()

    PL = dict(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font=dict(color="#94a3b8"), margin=dict(l=20, r=20, t=40, b=20))

    ca, cb = st.columns(2)

    with ca:
        st.subheader("Categorias")
        cats = {c: sum(1 for l in leads if l.get("Categoria") == c) for c in ["excelente","alta","moderada","baixa"]}
        fig = go.Figure(go.Pie(labels=list(cats.keys()), values=list(cats.values()), marker=dict(colors=[CAT_COLORS[c] for c in cats]), hole=.5, textinfo="label+value"))
        fig.update_layout(**PL, height=300, showlegend=False)
        st.plotly_chart(fig, key="ch_cat", width="stretch")

    with cb:
        st.subheader("Tipos")
        tc = {}
        for l in leads:
            tc[l["_tipo"]] = tc.get(l["_tipo"], 0) + 1
        ts = sorted(tc.items(), key=lambda x: x[1], reverse=True)
        fig = go.Figure(go.Bar(x=[t[0] for t in ts], y=[t[1] for t in ts], marker=dict(color=[f"rgba(99,102,241,{.4+.6*i/max(len(ts)-1,1)})" for i in range(len(ts))]), text=[t[1] for t in ts], textposition="outside"))
        fig.update_layout(**PL, height=300, xaxis=dict(showgrid=False), yaxis=dict(showgrid=False))
        st.plotly_chart(fig, key="ch_tipo", width="stretch")

    cc, cd = st.columns(2)

    with cc:
        st.subheader("Faixa de Preço")
        fx = {"Até 100k":0, "100-200k":0, "200-350k":0, "350-500k":0, "500k+":0}
        for l in leads:
            v = l["_valor"]
            if v <= 0: continue
            elif v <= 100000: fx["Até 100k"] += 1
            elif v <= 200000: fx["100-200k"] += 1
            elif v <= 350000: fx["200-350k"] += 1
            elif v <= 500000: fx["350-500k"] += 1
            else: fx["500k+"] += 1
        fig = go.Figure(go.Bar(x=list(fx.keys()), y=list(fx.values()), marker=dict(color=["#10b981","#34d399","#6366f1","#8b5cf6","#a78bfa"]), text=list(fx.values()), textposition="outside"))
        fig.update_layout(**PL, height=300, xaxis=dict(showgrid=False), yaxis=dict(showgrid=False))
        st.plotly_chart(fig, key="ch_preco", width="stretch")

    with cd:
        st.subheader("Top Bairros")
        bc = {}
        for l in leads:
            b = l.get("Bairro") or "Outros"
            if b == "Três Corações": b = "Outros"
            bc[b] = bc.get(b, 0) + 1
        bs = sorted(bc.items(), key=lambda x: x[1], reverse=True)[:8]
        fig = go.Figure(go.Bar(y=[b[0] for b in reversed(bs)], x=[b[1] for b in reversed(bs)], orientation="h", marker=dict(color=[f"rgba(129,140,248,{.3+.7*i/max(len(bs)-1,1)})" for i in range(len(bs))]), text=[b[1] for b in reversed(bs)], textposition="outside"))
        fig.update_layout(**PL, height=300, xaxis=dict(showgrid=False), yaxis=dict(showgrid=False))
        st.plotly_chart(fig, key="ch_bairro", width="stretch")

    st.subheader("Funnel do Pipeline")
    pd_data = {s: sum(1 for l in leads if l["_status"] == s) for s in PIPELINE_STAGES}
    fig = go.Figure(go.Funnel(y=list(pd_data.keys()), x=list(pd_data.values()), marker=dict(color=[STAGE_COLORS[s] for s in pd_data]), textinfo="value+percent initial"))
    fig.update_layout(**PL, height=260)
    st.plotly_chart(fig, key="ch_funnel", width="stretch")

    st.subheader("Scores")
    fig = go.Figure(go.Histogram(x=[l.get("Score",0) for l in leads], nbinsx=20, marker=dict(color="rgba(99,102,241,.6)", line=dict(color="#818cf8", width=1))))
    fig.update_layout(**PL, height=260, xaxis=dict(title="Score", showgrid=False), yaxis=dict(title="Leads", showgrid=False))
    st.plotly_chart(fig, key="ch_scores", width="stretch")
