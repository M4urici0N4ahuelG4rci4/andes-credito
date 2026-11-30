"""Punto de entrada del simulador.

    python -m generators.run_all seed --reset        # historia desde 2025-08 hasta hoy
    python -m generators.run_all live --interval 300 # empresa "viva"
"""

import sys

from generators import live, seed

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in {"seed", "live"}:
        raise SystemExit(__doc__)
    cmd = sys.argv.pop(1)
    (seed if cmd == "seed" else live).main()
