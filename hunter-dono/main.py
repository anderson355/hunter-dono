"""
Elevvo Hunter X — Entry Point
Executa o scraper completo (data/main_v5.py) ou inicia o dashboard Streamlit.

Uso:
    python main.py           → Executa scraper completo (Playwright)
    python main.py --dash    → Inicia dashboard Streamlit
"""

import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRAPER = ROOT / "data" / "main_v5.py"
DASHBOARD = ROOT / "dashboard.py"


def main():
    if "--dash" in sys.argv or "--dashboard" in sys.argv:
        print("\n  ELEVVO HUNTER X — Iniciando Dashboard...\n")
        subprocess.run(
            [sys.executable, "-m", "streamlit", "run", str(DASHBOARD)],
            cwd=str(ROOT),
        )
    else:
        print("\n  ELEVVO HUNTER X — Executando Scraper...\n")
        subprocess.run(
            [sys.executable, str(SCRAPER)],
            cwd=str(ROOT),
        )


if __name__ == "__main__":
    main()
