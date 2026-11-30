# Filas en `_rescued_data` (cambio de esquema en una fuente)

Los esquemas de bronze son explícitos (el contrato). Si la fuente agrega o cambia una columna, Auto Loader
no falla: guarda lo que no encaja en `_rescued_data` y la expectation `sin_datos_rescatados` lo registra.

1. Ver qué llegó: `SELECT _rescued_data, _file FROM <catalogo>.bronze.<tabla> WHERE _rescued_data IS NOT NULL LIMIT 20`.
2. ¿Columna nueva? Actualizar el contrato (`docs/contratos-de-datos/*.yml`) y el `schema =>` de bronze en un PR.
3. ¿Tipo cambiado (ej. monto como número con muchos decimales)? Hablar con el dueño de la fuente antes de aceptar.
4. Una vez deployado, reprocesar solo esa tabla: refresh selectivo con *full refresh* de la tabla bronze
   afectada (los archivos siguen en landing). **Pedir aprobación**: un full refresh reprocesa todo el histórico.
