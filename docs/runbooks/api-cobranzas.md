# API de cobranzas: extracción incompleta, 401 o 429

**Síntoma:** `IncompleteExtraction: La API informó N gestiones y se leyeron M`.
El watermark NO avanza, así que no se pierde nada: la próxima corrida vuelve a intentar.

1. Ver qué devuelve la API ahora:
   ```bash
   TOKEN=$(curl -s -X POST "$API_URL/oauth/token" -d grant_type=client_credentials \
     -d client_id=databricks-ingesta -d client_secret="$COBRANZAS_CLIENT_SECRET" | jq -r .access_token)
   curl -s -D - "$API_URL/cobranzas/v1/gestiones?limit=2" -H "Authorization: Bearer $TOKEN" | head -20
   ```
2. ¿La respuesta trae `next_page` en lugar de `next_cursor`? → **cambió el contrato de paginación**.
   Hablar con el equipo de cobranzas; mientras tanto, adaptar `CollectionsClient.iter_actions`
   con un test que reproduzca la respuesta nueva (`tests/test_http_clients.py`).
3. **401 repetidos**: el cliente renueva el token solo una vez por request. Si persiste, el secreto
   `cobranzas-client-secret` está mal o fue rotado.
4. **429**: el cliente respeta `Retry-After`. Si el job se hace lento, bajar `page_size` no ayuda;
   pedir más cupo o correr fuera del horario pico.
