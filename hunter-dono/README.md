# Elevvo Hunter X

Sistema inteligente de prospecção imobiliária para Três Corações - MG.
Captura leads da OLX, filtra particulares (anti-corretor), pontua por oportunidade e gerencia pipeline de negociação.

## Requisitos

- Python 3.11+

## Instalação

```bash
pip install -r requirements.txt
playwright install chromium
```

## Configuração

```bash
copy .env.example .env
```

Edite o `.env` com seu número de WhatsApp para receber notificações.

## Uso

### Dashboard interativo (Streamlit)

```bash
streamlit run dashboard.py
```

Ou via entry point:

```bash
python main.py --dash
```

### Scraper completo (Playwright)

```bash
python main.py
```

Ou diretamente:

```bash
cd data
python main_v5.py
```

### Agendamento automático (Windows)

Execute `windows_task.bat` como administrador para agendar execução diária às 08:00.

## Arquitetura

- `dashboard.py` — Dashboard Streamlit com pipeline, analytics e scoring
- `data/main_v5.py` — Scraper OLX com Playwright + enriquecimento + WhatsApp
- `data/lead_scoring.py` — Motor de pontuação (0-100) por 6 critérios
- `data/dashboard.html` — Dashboard HTML estático gerado pelo scraper
- `data/lead_status.json` — Pipeline de negociação (status de cada lead)
- `main.py` — Entry point unificado

## Funcionalidades

- Captura automática de imóveis da OLX (Três Corações - MG)
- Filtro anti-corretor/imobiliária
- Scoring inteligente (proprietário, preço, qualidade, região, recência, comercial)
- Pipeline de negociação (Novo > Em Contato > Negociando > Fechado)
- Analytics com gráficos (categorias, tipos, preços, bairros, funnel, scores)
- Rastreamento de contatos por lead
- Notificação WhatsApp
- Export Excel formatado
- Dashboard HTML estático (auto-gerado)
- Agendamento diário via Windows Task Scheduler
