# Caso 4 · "¿Es culpa del banco o de los clientes?"

**Quién pregunta:** Tesorería, después de ver muchos débitos rechazados · **Cuesta plata porque:** si es el banco,
se reclama y se cambia de proveedor; si son los clientes, es riesgo de crédito.

## La pregunta, como llega
> "Están rebotando muchos débitos automáticos. ¿El banco nos está fallando?"

## Por qué es ambigua
- "Rebotar" mezcla dos motivos con soluciones opuestas: **error del banco** (`ERROR_ARCHIVO_DEBITO`) vs.
  **cliente sin fondos** (`FONDOS_INSUFICIENTES`).
- La cantidad de rechazos sube aunque nada falle, porque la cartera crece: hay que mirar **tasas**, no cantidades.
- Un rechazo no es una pérdida si el cliente paga después por otro medio: hay que mirar el **recupero**.

## Resultado (`gold.caso_debitos_por_banco`, 2026)
| Banco | Intentos | Error del banco | Sin fondos |
|---|---|---|---|
| Banco Austral | 37.237 | 0,0 % | 4,87 % |
| Banco Cuyo | 17.655 | 0,0 % | 5,14 % |
| Banco Pampa | 27.758 | 0,0 % | 4,75 % |
| Banco del Plata | 29.177 | 0,0 % | 4,49 % |
| Billetera Ñandú | 25.572 | 0,0 % | 4,84 % |

Recupero dentro de 30 días de los rechazos por falta de fondos: **1,6 % a 2,6 %** (casi nunca se cobran solos).

![](img/caso4-debitos.png)

## Qué decide la empresa
- **No es el banco**: en este escenario no hay un solo error de archivo. Los rechazos son clientes sin saldo, parejos
  entre bancos → es riesgo de crédito y va a la estrategia de cobranza temprana (casi no se recuperan solos).
- Se deja una **alerta** por banco cuando la tasa de `ERROR_ARCHIVO_DEBITO` supere 1 % (en el escenario `historia`,
  Banco del Plata llega a 3,5 % y se recupera solo el 40 % de esos rechazos: ahí sí había que reclamar).

## Qué contesta Genie
| Pregunta al agente Cobranzas | Esperado |
|---|---|
| "¿Qué banco rechaza más débitos?" | Separar por motivo y mostrar **tasas** por banco, no cantidades. |
| "¿El banco nos falla?" | Responder con la tasa de `ERROR_ARCHIVO_DEBITO` por banco y el recupero a 30 días. |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿El banco nos está fallando con los débitos?** · ✅ bien

> Estás buscando ver las tasas de rechazo de débitos automáticos por banco, separando los rechazos causados por errores del banco y por fondos insuficientes del cliente, ordenados de mayor a menor tasa de error del banco.
>
> Según los datos, la tasa de error atribuida al banco en los débitos automáticos es **0%** en todos los casos analizados. Esto indica que **ningún banco está fallando por motivos propios** en el proceso de débito; los rechazos se deben exclusivamente a fondos insuficientes de los clientes. Las tasas de rechazo por fondos insuficientes varían entre los bancos, llegando hasta un máximo de **7,43%** en Banco Cuyo.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `bank`, `tasa_error_banco`, `tasa_sin_fondos` FROM `andes_credito_dev`.`gold`.`caso_debitos_por_banco` WHERE `bank` IS NOT NULL AND `tasa_error_banco` IS NOT NULL AND `tasa_sin_fondos` IS NOT NULL ORDER BY `tasa_error_banco` DESC
```

</details>

*Nota:* Separa rechazos por error del banco de fondos insuficientes y concluye que no es el banco.

<!-- genie:fin -->
