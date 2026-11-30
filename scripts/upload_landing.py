"""Sube archivos de landing (locales) al Volume de Unity Catalog con el SDK de Databricks.

Para Free Edition o cuando una fuente no es accesible desde Databricks (la API de la empresa corre afuera):
la ingesta se hace donde está la fuente y los archivos se dejan en el Volume, como haría un proveedor externo.

    python scripts/upload_landing.py --catalog andes_credito_dev payments collections
"""

import argparse
import io
from pathlib import Path

from databricks.sdk import WorkspaceClient

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--local", default="data/landing")
    ap.add_argument("subdirs", nargs="+", help="carpetas de landing a subir (payments, collections, core, ops, ...)")
    a = ap.parse_args()
    w = WorkspaceClient()
    root = Path(a.local)
    n = size = 0

    def parts(data: bytes, limit: int = 8_000_000):
        """Parte un JSONL en trozos de ~8 MB cortando por líneas (los archivos grandes se cortan en el proxy)."""
        start = 0
        while start < len(data):
            end = min(len(data), start + limit)
            if end < len(data):
                end = data.rfind(b"\n", start, end) + 1 or end
            yield data[start:end]
            start = end

    for sub in a.subdirs:
        for f in sorted((root / sub).rglob("*")):
            if f.is_file() and not f.name.startswith("."):
                rel = f.relative_to(root).as_posix()
                chunks = list(parts(f.read_bytes())) if f.suffix == ".jsonl" else [f.read_bytes()]
                for i, chunk in enumerate(chunks):
                    name = rel if len(chunks) == 1 else rel.replace(".jsonl", f"-p{i:03d}.jsonl")
                    w.files.upload(f"/Volumes/{a.catalog}/raw/landing/{name}", io.BytesIO(chunk), overwrite=True)
                    n += 1
                    size += len(chunk)
                print(f"  {rel}  ({f.stat().st_size / 1e6:.1f} MB, {len(chunks)} parte/s)")
    print(f"{n} archivos, {size / 1e6:.1f} MB")
