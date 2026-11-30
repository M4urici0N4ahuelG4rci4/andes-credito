"""Modelo de negocio simulado de AndesCrédito.

Todo lo que pasa en la "empresa" sale de acá: solicitudes, aprobaciones, cronogramas, si una cuota se paga
(y cuándo), rechazos de débito, reversos y gestiones de cobranza.

¿Qué hace subir la mora? Dos fuerzas que el análisis tiene que separar:

1. **La economía real** (no la controla nadie): el riesgo mensual de cada cliente se multiplica según la
   actividad real de su rubro (EMAE sectorial de INDEC, interanual, suavizado 3 meses y con 2 meses de rezago) y el
   salario real (salarios privados / IPC). Datos en ``generators/data/macro_real.json``.
2. **Lo que pasó adentro de la empresa** (``generators/escenario.py``): en modo ``historia`` es un escenario fijo
   y documentado; en modo ``ciego`` se sortea en secreto y se revela al final del análisis.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

from faker import Faker

from generators.escenario import Escenario, cargar
from source_apis.app.bureau_model import bureau_score

CENT = Decimal("0.01")
AR_OFFSET = timedelta(hours=3)  # Argentina = UTC-3

MACRO_PATH = Path(__file__).resolve().parent / "data" / "macro_real.json"
SENS_EMAE, SENS_SALARIO, MACRO_LAG_MESES = 2.5, 3.0, 2
BANKS = [("Banco Austral", 0.27), ("Banco del Plata", 0.22), ("Banco Pampa", 0.2), ("Banco Cuyo", 0.13),
         ("Billetera Ñandú", 0.18)]
PROVINCES = [("Buenos Aires", 0.38), ("CABA", 0.17), ("Córdoba", 0.12), ("Santa Fe", 0.1), ("Mendoza", 0.07),
             ("Tucumán", 0.05), ("Salta", 0.04), ("Neuquén", 0.04), ("Entre Ríos", 0.03)]
ACTIVITIES = [("GASTRONOMIA", 0.18), ("COMERCIO", 0.3), ("SERVICIOS", 0.22), ("OFICIOS", 0.14),
              ("TRANSPORTE", 0.08), ("TEXTIL", 0.08)]
SEGMENTS = [("MONOTRIBUTISTA", 0.55), ("EMPRENDEDOR", 0.33), ("PYME", 0.12)]
TERMS = [(6, 0.25), (9, 0.2), (12, 0.35), (18, 0.2)]
COLLECTORS = 24


def q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_EVEN)


def pick(rng: random.Random, options: list[tuple[str, float]]):
    r = rng.random() * sum(w for _, w in options)
    acc = 0.0
    for v, w in options:
        acc += w
        if r <= acc:
            return v
    return options[-1][0]


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    day = min(d.day, [31, 29 if y % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
    return date(y, m, day)


def ar_ts(d: date, hour: float) -> datetime:
    """Fecha local de Argentina + hora → timestamp UTC."""
    h = int(hour)
    mnt = int((hour - h) * 60)
    return datetime.combine(d, time(h, mnt), tzinfo=UTC) + AR_OFFSET


def french_schedule(principal: Decimal, annual_rate: Decimal, n: int, disbursed: date) -> list[dict]:
    """Sistema francés: cuota constante. La última cuota absorbe el redondeo."""
    r = annual_rate / Decimal(12)
    factor = (1 + r) ** n
    payment = q(principal * r * factor / (factor - 1))
    balance = principal
    out = []
    for k in range(1, n + 1):
        interest = q(balance * r)
        principal_part = q(payment - interest) if k < n else balance
        total = q(principal_part + interest)
        balance = q(balance - principal_part)
        out.append({
            "installment_number": k,
            "due_date": add_months(disbursed, k),
            "principal_amount": principal_part,
            "interest_amount": interest,
            "total_amount": total,
        })
    return out


def monthly_originations(month_start: date, scale: float) -> int:
    """Crecimiento de la cartera: ~2.700/mes al inicio → ~4.200/mes hoy (con scale=1)."""
    months = (month_start.year - 2025) * 12 + month_start.month - 8
    base = 2700 + 100 * months
    return max(1, int(base * scale))


@dataclass
class Ids:
    client: int = 100_000
    application: int = 500_000
    loan: int = 900_000
    installment: int = 10_000_000
    action: int = 1

    def next(self, kind: str) -> int:
        v = getattr(self, kind) + 1
        setattr(self, kind, v)
        return v


@dataclass
class Batch:
    clients: list[dict] = field(default_factory=list)
    applications: list[dict] = field(default_factory=list)
    loans: list[dict] = field(default_factory=list)
    installments: list[dict] = field(default_factory=list)
    plan: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)


class Macro:
    """Multiplicador de riesgo por rubro y mes a partir de datos reales de INDEC."""

    def __init__(self, path: Path = MACRO_PATH):
        import json

        d = json.loads(path.read_text(encoding="utf-8"))["drivers"]
        self.emae = d["emae_yoy"]
        self.salario = d["salario_real_yoy"]
        self._cache: dict = {}

    @staticmethod
    def _smooth(series: dict, month: str, k: int = 3) -> float:
        keys = sorted(m for m in series if m <= month)
        vals = [series[m] for m in keys[-k:]]
        return sum(vals) / len(vals) if vals else 0.0

    def mult(self, activity: str, d: date) -> float:
        key = (activity, d.year, d.month)
        if key not in self._cache:
            y, m = d.year, d.month - MACRO_LAG_MESES
            while m < 1:
                y, m = y - 1, m + 12
            month = f"{y:04d}-{m:02d}"
            e = self._smooth(self.emae.get(activity, self.emae["SERVICIOS"]), month)
            w = self._smooth(self.salario, month)
            self._cache[key] = max(0.5, min(2.5, math.exp(-SENS_EMAE * e - SENS_SALARIO * w)))
        return self._cache[key]


class Simulator:
    def __init__(self, seed: int, ids: Ids | None = None, existing_clients: list[dict] | None = None,
                 escenario: Escenario | None = None, macro: Macro | None = None):
        self.esc = escenario or cargar()
        self.macro = macro or Macro()
        self.rng = random.Random(seed)
        self.fake = Faker("es_AR")
        Faker.seed(seed)
        self.ids = ids or Ids()
        self.clients: list[dict] = existing_clients or []
        self._dnis = {c["dni"] for c in self.clients}

    # ------------------------------------------------------------------ clientes
    def _new_client(self, created_at: datetime) -> dict:
        while True:
            dni = str(self.rng.randint(20_000_000, 46_000_000))
            if dni not in self._dnis:
                break
        self._dnis.add(dni)
        first = self.fake.first_name()
        last = self.fake.last_name()
        c = {
            "client_id": self.ids.next("client"),
            "dni": dni,
            "full_name": f"{first} {last}",
            "email": f"{first}.{last}{self.rng.randint(1, 999)}@{self.rng.choice(['gmail.com', 'hotmail.com', 'yahoo.com.ar'])}".lower()
            .replace(" ", ""),
            "phone": f"+54 9 11 {self.rng.randint(2000, 6999)}-{self.rng.randint(1000, 9999)}",
            "birth_date": date(self.rng.randint(1962, 2003), self.rng.randint(1, 12), self.rng.randint(1, 28)),
            "province": pick(self.rng, PROVINCES),
            "segment": pick(self.rng, SEGMENTS),
            "activity": pick(self.rng, ACTIVITIES),
            "created_at": created_at,
            "updated_at": created_at,
        }
        self.clients.append(c)
        return c

    # --------------------------------------------------------------- originación
    def originate(self, created_at: datetime, batch: Batch) -> None:
        """Una solicitud nueva. Si se aprueba, crea préstamo, cronograma y plan de pagos."""
        d_local = (created_at - AR_OFFSET).date()
        if self.clients and self.rng.random() < 0.15:
            client = self.rng.choice(self.clients)  # cliente recurrente (renovación)
        else:
            client = self._new_client(created_at)
            batch.clients.append(client)

        esc = self.esc
        laxa = esc.activo("politica_laxa", d_local)
        policy = "v2" if laxa else "v1"
        score = max(300, min(900, bureau_score(client["dni"]) + self.rng.randint(-25, 25)))
        cutoff = laxa.params["score_minimo"] if laxa else 580
        max_amount = laxa.params["monto_maximo"] if laxa else 1_000_000
        amount = Decimal(int(math.exp(self.rng.uniform(math.log(100_000), math.log(max_amount))) // 1000 * 1000))
        plazos = esc.activo("mezcla_plazos", d_local)
        if plazos:
            sh = plazos.params["share_18_meses"]
            term = pick(self.rng, [(6, (1 - sh) * 0.3), (9, (1 - sh) * 0.25), (12, (1 - sh) * 0.45), (18, sh)])
        else:
            term = pick(self.rng, TERMS)
        fraude = esc.activo("fraude_partner", d_local)
        share_partner = fraude.params["share_partner"] if fraude else 0.12
        origin = pick(self.rng, [("APP", 0.82 - share_partner), ("REFERIDO", 0.18), ("PARTNER", share_partner)])
        is_fraud = bool(fraude and origin == "PARTNER" and self.rng.random() < fraude.params["tasa_fraude"])
        approved = (score >= cutoff and not (score < cutoff + 40 and self.rng.random() < 0.3)) or is_fraud
        app = {
            "application_id": self.ids.next("application"),
            "client_id": client["client_id"],
            "requested_amount": q(amount),
            "term_months": term,
            "origin_channel": origin,
            "policy_version": policy,
            "bureau_score": score,
            "decision": "APROBADA" if approved else "RECHAZADA",
            "rejection_reason": None if approved else ("SCORE_BAJO" if score < cutoff else "CAPACIDAD_DE_PAGO"),
            "created_at": created_at,
            "updated_at": created_at,
        }
        batch.applications.append(app)
        if not approved:
            return

        suba = esc.activo("suba_de_tasa", d_local)
        rate = Decimal(str(round(0.62 + (900 - score) / 600 * 0.55 + self.rng.uniform(-0.03, 0.03)
                                 + (suba.params["puntos_tna"] if suba else 0), 4)))
        channel = "DEBITO_AUTOMATICO" if self.rng.random() < 0.68 else "TRANSFERENCIA"
        bank = pick(self.rng, BANKS)
        disbursed = d_local + timedelta(days=self.rng.randint(0, 2))
        loan = {
            "loan_id": self.ids.next("loan"),
            "application_id": app["application_id"],
            "client_id": client["client_id"],
            "principal": q(amount),
            "annual_rate": rate,
            "term_months": term,
            "disbursed_at": disbursed,
            "status": "ACTIVO",
            "collection_channel": channel,
            "bank": bank,
            "created_at": created_at,
            "updated_at": created_at,
        }
        batch.loans.append(loan)
        insts = []
        for row in french_schedule(loan["principal"], rate, term, disbursed):
            row.update({
                "installment_id": self.ids.next("installment"),
                "loan_id": loan["loan_id"],
                "paid_amount": Decimal("0.00"),
                "status": "PENDIENTE",
                "paid_at": None,
                "updated_at": created_at,
            })
            insts.append(row)
        batch.installments.extend(insts)
        loan["_fraude"] = is_fraud
        loan["_mult_tasa"] = suba.params["mult_riesgo"] if suba else 1.0
        batch.plan.extend(self.plan_payments(client, app, loan, insts))
        loan.pop("_fraude")
        loan.pop("_mult_tasa")

    # ------------------------------------------------------------ comportamiento
    BASE_HAZARD = 0.0125

    def monthly_default_hazard(self, client: dict, app: dict, d: date, loan: dict | None = None) -> float:
        score = app["bureau_score"]
        h = self.BASE_HAZARD * math.exp((640 - score) / 95)
        h *= self.macro.mult(client["activity"], d)          # economía real del rubro + salario real
        laxa = self.esc.get("politica_laxa")
        if app["policy_version"] == "v2" and laxa:
            h *= laxa.params["mult_riesgo"]                 # montos altos estiran la capacidad de pago
        if loan is not None:
            h *= loan.get("_mult_tasa", 1.0)
        if client["segment"] == "PYME":
            h *= 0.8
        return min(h, 0.3)

    def plan_payments(self, client: dict, app: dict, loan: dict, insts: list[dict]) -> list[dict]:
        rng = self.rng
        defaulted_at: date | None = None
        cure_at: date | None = None
        plan = []
        for inst in insts:
            due: date = inst["due_date"]
            row = {
                "installment_id": inst["installment_id"],
                "loan_id": loan["loan_id"],
                "client_id": client["client_id"],
                "amount": inst["total_amount"],
                "due_date": due,
                "channel": loan["collection_channel"],
                "bank": loan["bank"],
                "attempt_ts": None,
                "attempt_reason": None,
                "planned_ts": None,
                "pay_channel": None,
                "reverse_ts": None,
                "attempt_done": False,
                "pay_done": False,
                "reverse_done": False,
            }
            if loan.get("_fraude") and defaulted_at is None:
                defaulted_at = due  # fraude: no paga ni la primera cuota y nunca se cura
            elif defaulted_at is None and rng.random() < self.monthly_default_hazard(client, app, due, loan):
                defaulted_at = due
                recorte = self.esc.activo("recorte_cobranzas", due)
                if rng.random() < 0.25 * (recorte.params["mult_cura"] if recorte else 1.0):
                    cure_at = due + timedelta(days=rng.randint(25, 80))
            debit = loan["collection_channel"] == "DEBITO_AUTOMATICO"

            if defaulted_at is not None and (cure_at is None or due > cure_at + timedelta(days=200)):
                # No paga. Si es débito automático, el intento rebota por falta de fondos.
                if debit:
                    row["attempt_ts"] = ar_ts(due, 6 + rng.random() * 3)
                    row["attempt_reason"] = "FONDOS_INSUFICIENTES"
            elif defaulted_at is not None and cure_at is not None and due <= cure_at:
                # Se "cura": paga todo lo atrasado de una (después de gestiones de cobranza).
                if debit:
                    row["attempt_ts"] = ar_ts(due, 6 + rng.random() * 3)
                    row["attempt_reason"] = "FONDOS_INSUFICIENTES"
                row["planned_ts"] = ar_ts(cure_at, 9 + rng.random() * 10)
                row["pay_channel"] = "TRANSFERENCIA"
            else:
                falla = self.esc.activo("falla_debito_banco", due)
                bank_fails = (debit and falla is not None and loan["bank"] == falla.params["banco"]
                              and rng.random() < falla.params["tasa_rechazo"])
                if bank_fails:
                    row["attempt_ts"] = ar_ts(due, 6 + rng.random() * 3)
                    row["attempt_reason"] = "ERROR_ARCHIVO_DEBITO"
                    if rng.random() < falla.params["tasa_pago_alternativo"]:
                        row["planned_ts"] = ar_ts(due + timedelta(days=rng.randint(2, 25)), 9 + rng.random() * 12)
                        row["pay_channel"] = "TRANSFERENCIA"
                    # si no paga por otra vía, queda impaga (mora "operativa")
                elif debit:
                    row["planned_ts"] = ar_ts(due, 6 + rng.random() * 3)
                    row["pay_channel"] = "DEBITO_AUTOMATICO"
                else:
                    r = rng.random()
                    delay = rng.randint(-4, 0) if r < 0.8 else rng.randint(1, 15) if r < 0.96 else rng.randint(16, 45)
                    row["planned_ts"] = ar_ts(due + timedelta(days=delay), 8 + rng.random() * 14)
                    row["pay_channel"] = "TRANSFERENCIA"
                if row["planned_ts"] is not None and rng.random() < 0.006:
                    row["reverse_ts"] = row["planned_ts"] + timedelta(days=rng.randint(1, 5), hours=rng.randint(0, 12))
            plan.append(row)
        return plan

    # --------------------------------------------------------------- cobranzas
    def collection_actions(self, loan_plan: list[dict], now: datetime) -> list[dict]:
        """Gestiones para cada período en que el préstamo tuvo cuotas vencidas impagas."""
        rng = self.rng
        actions = []
        overdue: list[tuple[date, date, dict]] = []
        for p in loan_plan:
            start = p["due_date"] + timedelta(days=3)
            paid = p["planned_ts"]
            if paid is not None and p["reverse_ts"] is None and (paid - AR_OFFSET).date() <= start:
                continue
            end_ts = paid if (paid is not None and p["reverse_ts"] is None) else now
            end = min((end_ts - AR_OFFSET).date(), p["due_date"] + timedelta(days=150), (now - AR_OFFSET).date())
            if end > start:
                overdue.append((start, end, p))
        if not overdue:
            return actions
        day = min(o[0] for o in overdue)
        last = max(o[1] for o in overdue)
        while day <= last:
            open_ = [o for o in overdue if o[0] <= day <= o[1]]
            if open_:
                amount_due = sum((o[2]["amount"] for o in open_), Decimal("0"))
                next_pay = min((o[2]["planned_ts"] for o in open_ if o[2]["planned_ts"]), default=None)
                ts = ar_ts(day, 9 + rng.random() * 9)
                if ts > now:
                    break
                actions.append(self.make_action(loan_plan[0], ts, next_pay, amount_due))
            recorte = self.esc.activo("recorte_cobranzas", day)
            lo = recorte.params["dias_entre_gestiones"] if recorte else 4
            day += timedelta(days=rng.randint(lo, lo + 4))
        return actions

    def make_action(self, p: dict, ts: datetime, next_pay: datetime | None, amount_due: Decimal) -> dict:
        rng = self.rng
        channel = pick(rng, [("LLAMADA", 0.6), ("WHATSAPP", 0.3), ("EMAIL", 0.1)])
        if next_pay is not None and timedelta(0) <= next_pay - ts <= timedelta(days=8) and rng.random() < 0.75:
            result = "PROMESA"
            promise_date = (next_pay - AR_OFFSET).date()
            promise_amount = amount_due
        else:
            result = pick(rng, [("NO_CONTESTA", 0.45), ("PROMESA", 0.25), ("RECHAZA", 0.17), ("NUMERO_ERRONEO", 0.05),
                                ("YA_PAGO", 0.03)])
            promise_date = (ts - AR_OFFSET).date() + timedelta(days=rng.randint(2, 7))
            promise_amount = q(amount_due * Decimal(rng.choice(["1", "1", "0.5", "0.3"])))
        notes = self.note(result, channel, promise_date, promise_amount)
        return {
            "action_id": self.ids.next("action"),
            "loan_id": p["loan_id"],
            "client_id": p["client_id"],
            "collector_id": rng.randint(1, COLLECTORS),
            "action_ts": ts,
            "channel": channel,
            "result": result,
            "notes": notes,
            "updated_at": ts,
        }

    def note(self, result: str, channel: str, promise_date: date, amount: Decimal) -> str:
        rng = self.rng
        monto = f"${int(amount):,}".replace(",", ".")
        fecha = promise_date.strftime("%d/%m")
        dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
        if result == "PROMESA":
            return rng.choice([
                f"Cliente se compromete a abonar {monto} el {fecha} por transferencia.",
                f"Habló el titular. Dice que cobra a fin de semana, promete pagar {monto} el {dias[promise_date.weekday()]} {fecha}.",
                f"Promesa de pago: {monto} para el {fecha}. Pide que no lo llamen al trabajo.",
                f"Contactado por {channel.lower()}. Va a depositar {monto} el día {fecha}, se le envió CBU.",
                f"Reconoce la deuda. Paga {monto} el {fecha} sin falta según dice.",
            ])
        if result == "NO_CONTESTA":
            return rng.choice(["No atiende, buzón de voz.", "Llamado sin respuesta.", "Mensaje enviado, sin leer.",
                               "Sonó y cortó.", ""])
        if result == "RECHAZA":
            return rng.choice(["Cliente dice que no puede pagar este mes, se quedó sin trabajo.",
                               "Molesto, dice que ya pagó y que revisen. No tiene comprobante.",
                               "Indica que el local cerró. No ofrece fecha.",
                               "Reclama que el débito le rebotó por error del banco, no quiere pagar recargo."])
        if result == "NUMERO_ERRONEO":
            return rng.choice(["Atiende otra persona, no conoce al titular.", "Número inexistente."])
        return rng.choice(["Dice que ya pagó ayer, envía comprobante por WhatsApp.", "Ya abonó, se verifica en sistema."])


def apply_plan_to_installment(inst: dict, plan_row: dict, now: datetime) -> None:
    """Estado del core (cuota) a la fecha ``now`` según el plan ejecutado."""
    paid = plan_row["planned_ts"] is not None and plan_row["planned_ts"] <= now
    reversed_ = paid and plan_row["reverse_ts"] is not None and plan_row["reverse_ts"] <= now
    if paid and not reversed_:
        inst["paid_amount"] = inst["total_amount"]
        inst["status"] = "PAGADA"
        inst["paid_at"] = plan_row["planned_ts"]
        inst["updated_at"] = plan_row["planned_ts"]
    elif reversed_:
        inst["updated_at"] = plan_row["reverse_ts"]
    plan_row["attempt_done"] = plan_row["attempt_ts"] is not None and plan_row["attempt_ts"] <= now
    plan_row["pay_done"] = paid
    plan_row["reverse_done"] = reversed_


def payment_events(plan_row: dict, now: datetime, rng: random.Random) -> list[dict]:
    """Eventos del procesador de pagos para las etapas del plan ya ocurridas (<= now)."""
    events = []
    base = {
        "loan_id": plan_row["loan_id"],
        "installment_id": plan_row["installment_id"],
        "client_id": plan_row["client_id"],
        "currency": "ARS",
    }
    if plan_row["attempt_ts"] is not None and plan_row["attempt_ts"] <= now:
        events.append(make_event(base, f"P{plan_row['installment_id']}A", "payment.rejected", plan_row["attempt_ts"],
                                 plan_row["amount"], "DEBITO_AUTOMATICO", plan_row["bank"], plan_row["attempt_reason"], rng))
    if plan_row["planned_ts"] is not None and plan_row["planned_ts"] <= now:
        pid = f"P{plan_row['installment_id']}"
        events.append(make_event(base, pid, "payment.approved", plan_row["planned_ts"], plan_row["amount"],
                                 plan_row["pay_channel"], plan_row["bank"], None, rng))
        if plan_row["reverse_ts"] is not None and plan_row["reverse_ts"] <= now:
            events.append(make_event(base, pid, "payment.reversed", plan_row["reverse_ts"], plan_row["amount"],
                                     plan_row["pay_channel"], plan_row["bank"], "DEBITO_DESCONOCIDO_POR_CLIENTE", rng))
    return events


def make_event(base: dict, payment_id: str, event_type: str, ts: datetime, amount: Decimal, channel: str, bank: str,
               reason: str | None, rng: random.Random) -> dict:
    # Latencia del procesador: normalmente segundos; a veces horas.
    delay = timedelta(seconds=rng.randint(1, 90)) if rng.random() < 0.97 else timedelta(hours=rng.randint(1, 30))
    return {
        **base,
        "event_id": f"evt_{payment_id}_{event_type.split('.')[1]}",
        "payment_id": payment_id,
        "event_type": event_type,
        "amount": format(amount, "f"),
        "channel": channel,
        "bank": bank,
        "reason": reason,
        "event_ts": ts.isoformat(),
        "sent_at": (ts + delay).isoformat(),
    }
