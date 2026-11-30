"""Pega las respuestas reales de Genie (docs/casos/genie_respuestas/*.json) en cada caso de docs/casos/.

Reemplaza la línea "Respuesta real de Genie: **pendiente** ..." (o una sección ya pegada, entre los
marcadores <!-- genie:inicio --> y <!-- genie:fin -->) por la pregunta, lo que contestó Genie, el SQL que
generó y la nota que le pusimos. Se puede correr las veces que haga falta.

    python scripts/casos/pegar_genie.py
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASOS = ROOT / "docs" / "casos"
RESP = CASOS / "genie_respuestas"

BIEN, PARCIAL, MAL = "✅ bien", "⚠️ parcial", "❌ mal"

# caso → [(archivo de respuestas, pregunta, calificación, nota)]
MAPA = {
    "01-por-que-subio-la-mora.md": [
        (
            "riesgo",
            "¿Por qué subió la mora en los últimos cuatro meses?",
            PARCIAL,
            "Usa bien la descomposición mezcla/tasa y ve que domina la tasa, pero reparte el aumento entre v2, APP, "
            "antigüedad y score como si fueran causas independientes.",
        ),
        (
            "riesgo-iteracion2",
            "¿Por qué subió la mora en los últimos cuatro meses?",
            PARCIAL,
            "Iteración 2 (instrucción: no sumar segmentos que se superponen; empezar por política). Ahora pone v2 "
            "primero, pero sigue listando APP y antigüedad al lado. Para separar causas hace falta el análisis "
            "controlado del caso (v2 dentro de cada canal), y Genie no lo arma solo. Por eso esta pregunta queda para "
            "el analista y no para el agente.",
        ),
        (
            "riesgo",
            "¿Los clientes nuevos son peores?",
            PARCIAL,
            "Ve que las cosechas recientes tienen más mora a 6 meses, pero no separa política ni canal: la respuesta "
            "es cierta y engañosa a la vez.",
        ),
    ],
    "02-cual-es-la-mora.md": [
        (
            "riesgo-roto",
            "¿Cuál es la mora?",
            MAL,
            "Agente sin metric view ni instrucciones (incidente 6): promedia la marca en_mora sobre todas las filas "
            'del snapshot y dice 5,82% "al último corte".',
        ),
        (
            "riesgo-arreglado",
            "¿Cuál es la mora?",
            BIEN,
            "Con la metric view gold.mv_cartera y la instrucción de definición oficial: 9,2%, igual que el análisis "
            "local y el dashboard.",
        ),
        (
            "riesgo",
            "¿Cuál es la mora de cobranzas?",
            MAL,
            'Interpretó "de cobranzas" como "por canal de cobro" y devolvió la mora oficial abierta por canal.',
        ),
        (
            "riesgo-iteracion2",
            "¿Cuál es la mora de cobranzas?",
            BIEN,
            "Iteración 2 (instrucción: para Cobranzas la mora es desde 1 día): 13,2% de cobranzas vs 9,2% oficial, "
            "y explica la diferencia.",
        ),
    ],
    "03-conviene-aprobar-scores-bajos.md": [
        (
            "riesgo",
            "¿Nos conviene aprobar clientes con score bajo?",
            BIEN,
            "Usa gold.caso_margen_por_score: margen esperado −1,0% debajo de 540, positivo arriba.",
        ),
    ],
    "04-banco-o-clientes.md": [
        (
            "cobranzas",
            "¿El banco nos está fallando con los débitos?",
            BIEN,
            "Separa rechazos por error del banco de fondos insuficientes y concluye que no es el banco.",
        ),
    ],
    "05-sirven-las-promesas.md": [
        (
            "cobranzas",
            "¿Las promesas de pago hacen que los clientes paguen?",
            MAL,
            "Contesta otra pregunta: la tasa de cumplimiento de promesas (39%). No dice nada sobre si la promesa "
            "causa el pago.",
        ),
        (
            "cobranzas-iteracion2",
            "¿Las promesas de pago hacen que los clientes paguen?",
            BIEN,
            "Iteración 2 (instrucción: es una pregunta causal, comparar dentro del mismo tramo y avisar el sesgo): "
            "compara por tramo, dice que es correlación y propone un experimento.",
        ),
    ],
    "06-cuanto-vamos-a-perder.md": [
        (
            "riesgo",
            "¿Cuánto vamos a perder?",
            BIEN,
            "Pide aclarar el horizonte en vez de inventar un número. Es lo que tiene que hacer con una pregunta así.",
        ),
    ],
    "07-la-lista-de-cobranza-sirve.md": [
        (
            "cobranzas",
            "¿La lista de cobranza funciona?",
            BIEN,
            "Backtest por decil de prioridad: el recupero cae de forma monótona del decil 1 al 10.",
        ),
        ("cobranzas", "¿A qué 10 clientes llamo primero hoy?", BIEN, "Usa la lista priorizada del día."),
    ],
    "08-es-la-economia.md": [
        (
            "riesgo",
            "¿La mora sube por la inflación?",
            MAL,
            "Ve que la mora y la inflación suben juntas y lo presenta como explicación. Correlación temporal pura.",
        ),
        (
            "riesgo-iteracion2",
            "¿La mora sube por la inflación?",
            BIEN,
            "Iteración 2 (instrucción: comparar rubros con distinta actividad): la mora sube en todos los rubros, aun "
            "donde la actividad no cae, así que la macro no lo explica.",
        ),
        (
            "riesgo",
            "¿Subieron las tasas de los préstamos nuevos?",
            BIEN,
            "Compara dentro de cada banda de score: las tasas no subieron.",
        ),
    ],
}

INICIO, FIN = "<!-- genie:inicio -->", "<!-- genie:fin -->"


def bloque(items) -> str:
    out = [
        INICIO,
        "",
        "### Respuesta real de Genie",
        "",
        "Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió "
        "la Conversation API (`scripts/genie_ask.py`); captura en "
        "[`docs/capturas/databricks/24-genie-ambiguas.png`](../capturas/databricks/24-genie-ambiguas.png).",
        "",
    ]
    for archivo, pregunta, calif, nota in items:
        d = json.loads((RESP / f"{archivo}.json").read_text())
        r = next(x for x in d["respuestas"] if x["pregunta"] == pregunta)
        etiqueta = {"riesgo-roto": " (agente roto)", "riesgo-arreglado": " (agente arreglado)"}.get(
            archivo, ""
        )
        if archivo.endswith("iteracion2"):
            etiqueta = " (iteración 2)"
        out += [f"**{pregunta}**{etiqueta} · {calif}", ""]
        for t in r.get("texto") or []:
            out += ["> " + line if line else ">" for line in t.splitlines()] + [">"]
        if out[-1] == ">":
            out.pop()
        if r.get("sql"):
            out += [
                "",
                "<details><summary>SQL que generó Genie</summary>",
                "",
                "```sql",
                r["sql"].strip(),
                "```",
                "",
                "</details>",
            ]
        out += ["", f"*Nota:* {nota}", ""]
    out.append(FIN)
    return "\n".join(out)


def main() -> None:
    for nombre, items in MAPA.items():
        p = CASOS / nombre
        s = p.read_text(encoding="utf-8")
        nuevo = bloque(items)
        if INICIO in s:
            s = re.sub(re.escape(INICIO) + ".*?" + re.escape(FIN), lambda _, t=nuevo: t, s, flags=re.S)
        else:
            s, n = re.subn(
                r"^.*Respuesta real de Genie: \*\*pendiente\*\*.*$",
                lambda _, t=nuevo: t,
                s,
                count=1,
                flags=re.M,
            )
            if not n:
                s = s.rstrip() + "\n\n" + nuevo + "\n"
        p.write_text(s, encoding="utf-8")
        print("ok", p.relative_to(ROOT))


if __name__ == "__main__":
    main()
