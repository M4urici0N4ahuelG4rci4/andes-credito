"""Prepara (o limpia) el workspace de Azure Databricks para AndesCrédito. Idempotente.

    python scripts/plataforma/databricks_azure.py setup        # warehouse, storage, catálogo, secretos, grupos, usuario demo
    python scripts/plataforma/databricks_azure.py demo-user    # (re)crea el usuario de capturas y deja la clave en $CAP_PASS
    python scripts/plataforma/databricks_azure.py teardown     # borra el usuario de capturas de Entra ID

Autenticación: DATABRICKS_HOST + DATABRICKS_AUTH_TYPE=azure-cli (la sesión de `az login` / OIDC de GitHub).
Lee las salidas de Terraform (infra/terraform/tf.sh: STORAGE_ACCOUNT, ACCESS_CONNECTOR_ID, KEY_VAULT) del entorno.

Por qué cada cosa:
- Storage credential + external location: en Azure, Unity Catalog guarda las tablas en NUESTRO storage (ADLS Gen2)
  y accede con la identidad del Access Connector, sin claves.
- Secret scope respaldado por Databricks con los valores de Key Vault: un scope respaldado por Key Vault solo se puede
  crear con un token de usuario, no con el service principal de CI. Key Vault sigue siendo la fuente de verdad.
- Usuario de capturas: la interfaz web pide login; el service principal no puede loguearse. Se crea un usuario de
  Entra ID con clave aleatoria que nunca sale del job, se usa para las capturas y se borra con `down`.
"""

import json
import os
import secrets
import string
import subprocess
import sys
import time
import urllib.error
import urllib.request

from databricks.sdk import WorkspaceClient
from databricks.sdk.service import catalog as uc
from databricks.sdk.service import sql as dbsql

CATALOG = os.getenv("CATALOG", "andes_credito_dev")
SCOPE = os.getenv("SECRET_SCOPE", "andes-credito")
WAREHOUSE = "andes-credito"
GROUPS = ["data_engineers", "riesgo_analistas", "cobranzas_gestores", "directorio", "pii_readers"]
KV_SECRETS = ["pg-core-dsn", "api-base-url", "cobranzas-client-id", "cobranzas-client-secret", "bureau-api-key",
              "eventhub-connection-string"]
CAP_NICK = "capturas-andes"


def gh_env(key: str, value: str, secret: bool = False) -> None:
    if os.getenv("GITHUB_ACTIONS"):
        if secret:
            print(f"::add-mask::{value}")
        with open(os.environ["GITHUB_ENV"], "a") as f:
            f.write(f"{key}={value}\n")
    if not secret:
        print(f"{key}={value}")


def az(*args: str) -> str:
    return subprocess.run(["az", *args], check=True, capture_output=True, text=True).stdout.strip()


def sql(w: WorkspaceClient, wh: str, stmt: str) -> None:
    r = w.statement_execution.execute_statement(warehouse_id=wh, statement=stmt, wait_timeout="50s")
    while r.status.state in (dbsql.StatementState.PENDING, dbsql.StatementState.RUNNING):
        time.sleep(3)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != dbsql.StatementState.SUCCEEDED:
        raise RuntimeError(f"{stmt[:80]}…: {r.status.error.message if r.status.error else r.status.state}")


def warehouse(w: WorkspaceClient) -> str:
    for x in w.warehouses.list():
        if x.name == WAREHOUSE:
            return x.id
    x = w.warehouses.create_and_wait(
        name=WAREHOUSE, cluster_size="2X-Small", min_num_clusters=1, max_num_clusters=1, auto_stop_mins=10,
        enable_serverless_compute=True, warehouse_type=dbsql.CreateWarehouseRequestWarehouseType.PRO)
    return x.id


def storage(w: WorkspaceClient, wh: str) -> None:
    sa, ac = os.environ["STORAGE_ACCOUNT"], os.environ["ACCESS_CONNECTOR_ID"]
    cred, loc = "andes_credito_lake", "andes_credito_lake"
    url = f"abfss://lakehouse@{sa}.dfs.core.windows.net/"
    if not any(c.name == cred for c in w.storage_credentials.list()):
        w.storage_credentials.create(name=cred, azure_managed_identity=uc.AzureManagedIdentityRequest(
            access_connector_id=ac), comment="Access Connector de AndesCrédito (infra/terraform)")
    if not any(x.name == loc for x in w.external_locations.list()):
        for intento in range(10):  # el rol sobre el storage tarda unos minutos en propagarse
            try:
                w.external_locations.create(name=loc, url=url, credential_name=cred, comment="Storage del lakehouse")
                break
            except Exception as exc:  # noqa: BLE001
                if intento == 9:
                    raise
                print(f"   external location todavía no valida ({str(exc)[:120]}), reintento en 30 s")
                time.sleep(30)
    sql(w, wh, f"CREATE CATALOG IF NOT EXISTS {CATALOG} MANAGED LOCATION '{url}{CATALOG}' "
               "COMMENT 'AndesCrédito: lakehouse (bronze/silver/gold/ops)'")


def system_tables(w: WorkspaceClient, wh: str) -> None:
    """Habilita los esquemas de sistema que usa el agente DataOps (si la identidad tiene permisos de admin)."""
    try:
        ms = w.metastores.current()
        for schema in ["lakeflow", "billing", "access"]:
            try:
                w.system_schemas.enable(ms.metastore_id, schema)
            except Exception as exc:  # noqa: BLE001
                print(f"   system.{schema}: {str(exc)[:120]}")
        sql(w, wh, "GRANT USE CATALOG ON CATALOG system TO `account users`")
        for schema in ["lakeflow", "billing"]:
            sql(w, wh, f"GRANT USE SCHEMA, SELECT ON SCHEMA system.{schema} TO `account users`")
        print("tablas de sistema habilitadas")
    except Exception as exc:  # noqa: BLE001
        print(f"::warning::tablas de sistema sin acceso ({str(exc)[:160]}). Las funciones del agente DataOps que las "
              "usan se omiten; un admin del metastore puede habilitarlas (ver docs/plataforma.md).")


def secret_scope(w: WorkspaceClient) -> None:
    if not any(s.name == SCOPE for s in w.secrets.list_scopes()):
        w.secrets.create_scope(SCOPE)
    kv = os.environ["KEY_VAULT"]
    for name in KV_SECRETS:
        value = az("keyvault", "secret", "show", "--vault-name", kv, "-n", name, "--query", "value", "-o", "tsv")
        w.secrets.put_secret(SCOPE, name, string_value=value)
    print(f"secret scope {SCOPE}: {len(KV_SECRETS)} secretos copiados desde Key Vault {kv}")


def groups(w: WorkspaceClient) -> None:
    existing = {g.display_name for g in w.groups.list(attributes="displayName")}
    for g in GROUPS:
        if g not in existing:
            try:
                w.groups.create(display_name=g)
            except Exception as exc:  # noqa: BLE001
                print(f"   grupo {g}: {str(exc)[:120]}")
    # La identidad que corre los jobs (el service principal de CI) va a data_engineers y pii_readers:
    # el extractor del buró necesita leer los DNI sin máscara (la máscara usa is_member('pii_readers')).
    from databricks.sdk.service import iam
    me = w.current_user.me()
    for g in ["data_engineers", "pii_readers"]:
        try:
            grp = next(iter(w.groups.list(filter=f'displayName eq "{g}"')))
            w.groups.patch(grp.id, operations=[iam.Patch(op=iam.PatchOp.ADD, path="members",
                                                         value=[{"value": me.id}])],
                           schemas=[iam.PatchSchema.URN_IETF_PARAMS_SCIM_API_MESSAGES_2_0_PATCH_OP])
            print(f"   identidad de los jobs agregada a {g}")
        except Exception as exc:  # noqa: BLE001
            print(f"   {g}: {str(exc)[:120]}")


# ---------------------------------------------------------------- usuario de capturas (Entra ID)
def graph(method: str, path: str, body: dict | None = None) -> dict:
    token = az("account", "get-access-token", "--resource-type", "ms-graph", "--query", "accessToken", "-o", "tsv")
    req = urllib.request.Request(f"https://graph.microsoft.com/v1.0{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def demo_user(w: WorkspaceClient, wh: str | None = None) -> str:
    domain = os.environ["AZURE_DOMAIN"]
    upn = f"{CAP_NICK}@{domain}"
    alphabet = string.ascii_letters + string.digits
    password = "Aa1!" + "".join(secrets.choice(alphabet) for _ in range(28))
    profile = {"forceChangePasswordNextSignIn": False, "password": password}
    kv = os.environ.get("KEY_VAULT")
    # Cambiarle la clave a un usuario existente requiere un rol de directorio que el service principal no tiene
    # (403). Por eso: la clave se guarda en Key Vault al crear el usuario y se reusa; si el usuario existe pero
    # la clave no está, se borra y se recrea (User.ReadWrite.All sí permite crear y borrar).
    saved = totp_saved = ""
    if kv:
        try:
            saved = az("keyvault", "secret", "show", "--vault-name", kv, "-n", "capturas-pass", "--query", "value",
                       "-o", "tsv")
        except subprocess.CalledProcessError:
            saved = ""
        try:
            totp_saved = az("keyvault", "secret", "show", "--vault-name", kv, "-n", "capturas-totp", "--query", "value",
                            "-o", "tsv")
        except subprocess.CalledProcessError:
            totp_saved = ""
    try:
        u = graph("GET", f"/users/{upn}")
        oid = u["id"]
        # Si el usuario ya existía pero no tenemos su clave TOTP, puede tener una app de autenticación registrada que
        # no podemos usar (el portal de Azure siempre pide el código): se recrea y vuelve a registrarse en el login.
        if saved and totp_saved not in ("", "none"):
            password = saved
        else:
            graph("DELETE", f"/users/{u['id']}")
            time.sleep(10)
            raise urllib.error.HTTPError(upn, 404, "recrear", None, None)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        nuevo = graph("POST", "/users", {"accountEnabled": True, "displayName": "Capturas AndesCrédito (temporal)",
                                 "mailNickname": CAP_NICK, "userPrincipalName": upn, "passwordProfile": profile,
                                 "usageLocation": "AR"})
        oid = nuevo["id"]   # el GET por nombre tarda en ver al usuario recién creado (replicación de Entra ID)
        if kv:
            az("keyvault", "secret", "set", "--vault-name", kv, "-n", "capturas-pass", "--value", password, "-o", "none")
            # usuario nuevo = sin app de autenticación registrada
            az("keyvault", "secret", "set", "--vault-name", kv, "-n", "capturas-totp", "--value", "none", "-o", "none")
    # Portal de Azure: rol Lector sobre el resource group del proyecto (solo ver, nada de secretos ni cambios)
    if os.getenv("RG") and os.getenv("AZURE_SUBSCRIPTION_ID"):
        scope = f"/subscriptions/{os.environ['AZURE_SUBSCRIPTION_ID']}/resourceGroups/{os.environ['RG']}"
        for intento in range(8):   # un usuario recién creado puede tardar en verse desde Azure RBAC
            try:
                az("role", "assignment", "create", "--assignee-object-id", oid, "--assignee-principal-type", "User",
                   "--role", "Reader", "--scope", scope, "-o", "none")
                print("usuario de capturas: rol Lector sobre el resource group")
                break
            except subprocess.CalledProcessError as exc:
                if intento == 7:
                    print(f"::warning::no se pudo dar rol Lector al usuario de capturas: {exc.stderr[-300:]}")
                time.sleep(15)
    # En el workspace: usuario + grupo admins (ve jobs, pipelines y dashboards del service principal)
    users = list(w.users.list(filter=f'userName eq "{upn}"'))
    uid = users[0].id if users else w.users.create(user_name=upn, display_name="Capturas AndesCrédito").id
    admins = next(g for g in w.groups.list(filter='displayName eq "admins"'))
    from databricks.sdk.service import iam
    w.groups.patch(admins.id, operations=[iam.Patch(op=iam.PatchOp.ADD, path="members",
                                                       value=[{"value": uid}])],
                   schemas=[iam.PatchSchema.URN_IETF_PARAMS_SCIM_API_MESSAGES_2_0_PATCH_OP])
    if wh:
        sql(w, wh, f"GRANT USE CATALOG, USE SCHEMA, SELECT, EXECUTE, READ VOLUME ON CATALOG {CATALOG} TO `{upn}`")
    gh_env("CAP_USER", upn)
    gh_env("CAP_PASS", password, secret=True)
    totp = ""
    if kv:
        try:
            totp = az("keyvault", "secret", "show", "--vault-name", kv, "-n", "capturas-totp", "--query", "value", "-o", "tsv")
        except subprocess.CalledProcessError:
            totp = ""
    if totp and totp != "none":
        gh_env("CAP_TOTP", totp, secret=True)
    return upn


def teardown() -> None:
    """Antes de borrar el resource group: lo que vive en el metastore (nivel cuenta) no se borra con el workspace."""
    if os.getenv("DATABRICKS_HOST"):
        w = WorkspaceClient()
        try:
            wh = warehouse(w)
            sql(w, wh, f"DROP CATALOG IF EXISTS {CATALOG} CASCADE")
            print(f"catálogo {CATALOG} borrado")
        except Exception as exc:  # noqa: BLE001
            print(f"catálogo: {str(exc)[:200]}")
        for fn, name in [(w.external_locations.delete, "andes_credito_lake"),
                         (w.storage_credentials.delete, "andes_credito_lake")]:
            try:
                fn(name, force=True)
                print(f"{name} borrado")
            except Exception as exc:  # noqa: BLE001
                print(f"{name}: {str(exc)[:200]}")
    domain = os.environ.get("AZURE_DOMAIN")
    if not domain:
        return
    try:
        u = graph("GET", f"/users/{CAP_NICK}@{domain}")
        graph("DELETE", f"/users/{u['id']}")
        print("usuario de capturas borrado de Entra ID")
    except urllib.error.HTTPError as e:
        print(f"usuario de capturas: {e.code} (nada que borrar)")


def setup() -> None:
    w = WorkspaceClient()
    # Un workspace recién creado tarda en quedar registrado en la cuenta de Databricks: hasta entonces la API
    # responde "Did not find workspace with specified org ID". Se espera hasta ~20 minutos.
    for intento in range(40):
        try:
            print("identidad:", w.current_user.me().user_name)
            break
        except Exception as exc:  # noqa: BLE001
            if intento == 39:
                raise
            print(f"   workspace todavía no disponible ({str(exc).splitlines()[-1][:120]}); reintento en 30 s")
            time.sleep(30)
            w = WorkspaceClient()
    wh = warehouse(w)
    gh_env("DATABRICKS_WAREHOUSE_ID", wh)
    gh_env("BUNDLE_VAR_warehouse_id", wh)
    storage(w, wh)
    system_tables(w, wh)
    secret_scope(w)
    groups(w)
    # Mail para notificaciones de jobs/pipeline: tiene que ser una dirección válida (el default del bundle es el
    # application id del service principal, que la API rechaza).
    fallback = f"{CAP_NICK}@{os.environ['AZURE_DOMAIN']}" if os.getenv("AZURE_DOMAIN") else ""
    if os.getenv("NOTIFICATION_EMAIL") or fallback:
        gh_env("BUNDLE_VAR_notification_email", os.getenv("NOTIFICATION_EMAIL") or fallback)
    if os.getenv("AZURE_DOMAIN"):
        try:
            demo_user(w, wh)
        except Exception as exc:  # noqa: BLE001  (las capturas son opcionales: no frenan el deploy)
            print(f"::warning::usuario de capturas no creado: {exc}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "setup"
    if cmd == "setup":
        setup()
    elif cmd == "demo-user":
        w = WorkspaceClient()
        demo_user(w, os.getenv("DATABRICKS_WAREHOUSE_ID") or warehouse(w))
    elif cmd == "teardown":
        teardown()
    else:
        raise SystemExit(__doc__)
