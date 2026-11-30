# Alerta de costo del buró

**Síntoma:** alerta `Costo del buró de hoy por encima del presupuesto` o control `costo_buro_hoy` en WARN/FAIL.

1. `SELECT * FROM <catalogo>.gold.costos_buro_diario ORDER BY fecha DESC LIMIT 7` —
   ¿subieron las consultas (más clientes nuevos) o los **intentos** (timeouts)?
2. Si `intentos >> consultas_ok`: el buró está lento. El cliente ya corta en 2 intentos por DNI y el job
   no tiene reintentos. **Pausar la tarea** `extract_bureau` hasta que el proveedor normalice
   (los DNIs pendientes se toman en la próxima corrida: nada se pierde).
3. Si `consultas_ok` es alto: revisar que la caché funcione
   (`silver.bureau_reports.times_queried > 1` dentro de 180 días = bug).
4. Pedir al proveedor la nota de crédito por consultas que no respondieron (tenemos el log de intentos).
