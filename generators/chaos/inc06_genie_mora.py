"""Incidente #6 — Genie responde mal la mora.

Despliega el Genie Agent de Riesgo en su versión "rota" (tabla cruda, sin metric
view ni instrucciones) y abre el ticket del directorio. Para arreglarlo:
``python scripts/deploy_genie.py --agent riesgo`` (versión buena) y
``python scripts/genie_eval.py --agent riesgo`` para comprobarlo.

    python -m generators.chaos.inc06_genie_mora --catalog andes_credito_dev --warehouse-id <id>
"""

import argparse
import subprocess
import sys

from generators.chaos.common import ROOT, open_ticket

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--warehouse-id", required=True)
    a = ap.parse_args()
    subprocess.run([sys.executable, str(ROOT / "scripts" / "deploy_genie.py"), "--catalog", a.catalog,
                    "--warehouse-id", a.warehouse_id, "--agent", "riesgo", "--broken"], check=True)
    open_ticket("Directorio", "URGENTE", "Genie dice otra cosa que el dashboard",
                "Le pregunté a Genie '¿cuál es la mora?' y me dijo casi 12 %. El dashboard de Riesgo dice 9 %. "
                "Mañana presentamos al directorio, ¿cuál es el número correcto?", incident="6")
