import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
import boto3
from boto3.dynamodb.conditions import Key

# ==========================================
# 1. CONFIGURACIÓN Y CONEXIÓN A DYNAMODB
# ==========================================
dynamodb = boto3.resource("dynamodb")

USUARIOS_TABLE = os.environ.get("USUARIOS_TABLE", "CASIP_Usuarios")
ORDENES_TABLE = os.environ.get("ORDENES_TABLE", "CASIP_Ordenes")
HISTORIAL_TABLE = os.environ.get("HISTORIAL_TABLE", "CASIP_HistorialEstado")
JWT_SECRET = os.environ.get("JWT_SECRET", "clave-temporal-cambiar-en-env")
JWT_EXP_SECONDS = int(os.environ.get("JWT_EXP_SECONDS", "28800"))  # 8 horas

t_usuarios = dynamodb.Table(USUARIOS_TABLE)
t_ordenes = dynamodb.Table(ORDENES_TABLE)
t_historial = dynamodb.Table(HISTORIAL_TABLE)

# Catálogo de estados y transiciones permitidas (reglas de negocio)
ESTADOS_VALIDOS = {"PENDIENTE", "ASIGNADA", "EN_PROCESO", "COMPLETADA", "CANCELADA"}
TRANSICIONES_VALIDAS = {
    "PENDIENTE": {"ASIGNADA", "CANCELADA"},
    "ASIGNADA": {"EN_PROCESO", "CANCELADA"},
    "EN_PROCESO": {"COMPLETADA", "CANCELADA"},
    "COMPLETADA": set(),
    "CANCELADA": set(),
}


# ==========================================
# 2. UTILIDADES DE RESPUESTA Y SEGURIDAD
# ==========================================
class DecimalEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        return super().default(obj)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_response(status_code, data=None, message="OK", error_code=None):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,Authorization",
            "Access-Control-Allow-Methods": "GET,POST,PATCH,OPTIONS",
        },
        "body": json.dumps(
            {"data": data, "message": message, "errorCode": error_code},
            cls=DecimalEncoder,
        ),
    }


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256$100000${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        _, iterations, salt, hash_hex = stored_hash.split("$")
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iterations)
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("utf-8")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_jwt(payload: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    body = dict(payload)
    body["iat"] = int(time.time())
    body["exp"] = int(time.time()) + JWT_EXP_SECONDS

    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(body, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("utf-8")
    sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def verify_jwt(token: str):
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        h_b64, p_b64, s_b64 = parts
        signing_input = f"{h_b64}.{p_b64}".encode("utf-8")
        expected_sig = _b64url_encode(
            hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
        )
        if not hmac.compare_digest(expected_sig, s_b64):
            return None
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def get_auth_user(event):
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    auth = headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    return verify_jwt(auth.split(" ", 1)[1].strip())


def parse_body(event):
    raw = event.get("body")
    if not raw:
        return {}
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def registrar_historial(orden_id, estado_anterior, estado_nuevo, cambiado_por, observacion=""):
    fecha = now_iso()
    historial_id = str(uuid.uuid4())
    t_historial.put_item(
        Item={
            "ordenId": orden_id,
            "fechaCambioHistorial": f"{fecha}#{historial_id}",
            "historialId": historial_id,
            "estadoAnterior": estado_anterior,
            "estadoNuevo": estado_nuevo,
            "cambiadoPor": cambiado_por,
            "fechaCambio": fecha,
            "observacion": observacion or "",
        }
    )


# ==========================================
# 3. OPERACIONES DE NEGOCIO (HANDLERS)
# ==========================================
def handle_login(event):
    data = parse_body(event)
    correo = (data.get("correo") or "").strip().lower()
    password = data.get("password") or ""

    if not correo or not password:
        return build_response(400, None, "Correo y contraseña requeridos", "VALIDATION_ERROR")

    res = t_usuarios.query(
        IndexName="correo-index",
        KeyConditionExpression=Key("correo").eq(correo),
    )
    items = res.get("Items", [])
    if not items:
        return build_response(401, None, "Credenciales inválidas", "AUTH_INVALID")

    user = items[0]
    if not user.get("activo", True) or not verify_password(password, user.get("passwordHash", "")):
        return build_response(401, None, "Credenciales inválidas", "AUTH_INVALID")

    token = create_jwt({
        "usuarioId": user["usuarioId"],
        "correo": user["correo"],
        "nombre": user["nombre"],
        "rol": user["rol"],
    })

    return build_response(
        200,
        {
            "token": token,
            "usuario": {
                "usuarioId": user["usuarioId"],
                "nombre": user["nombre"],
                "correo": user["correo"],
                "rol": user["rol"],
            },
        },
        "Inicio de sesión exitoso",
    )


def handle_list_ordenes(event, user):
    params = event.get("queryStringParameters") or {}
    rol = user.get("rol")

    if rol == "tecnico":
        fecha = (params.get("fecha") or "").strip()  # formato yyyy-MM-dd
        key_expr = Key("tecnicoId").eq(user["usuarioId"])
        if fecha:
            key_expr = key_expr & Key("fechaProgramada").begins_with(fecha)

        res = t_ordenes.query(
            IndexName="tecnicoId-fechaProgramada-index",
            KeyConditionExpression=key_expr,
        )
        return build_response(200, res.get("Items", []), "Órdenes del técnico consultadas")

    if rol == "supervisor":
        estado = (params.get("estado") or "").strip().upper()
        fecha_desde = (params.get("fechaDesde") or "").strip()
        fecha_hasta = (params.get("fechaHasta") or "").strip()
        tecnico_filtro = (params.get("tecnicoId") or "").strip()

        if estado:
            if estado not in ESTADOS_VALIDOS:
                return build_response(400, None, "Estado de filtro inválido", "INVALID_STATUS")
            key_expr = Key("estado").eq(estado)
            if fecha_desde and fecha_hasta:
                key_expr = key_expr & Key("fechaCreacion").between(
                    f"{fecha_desde}T00:00:00Z", f"{fecha_hasta}T23:59:59Z"
                )
            elif fecha_desde:
                key_expr = key_expr & Key("fechaCreacion").gte(f"{fecha_desde}T00:00:00Z")

            res = t_ordenes.query(
                IndexName="estado-fechaCreacion-index",
                KeyConditionExpression=key_expr,
            )
            items = res.get("Items", [])
        else:
            res = t_ordenes.scan()
            items = res.get("Items", [])
            if fecha_desde:
                items = [o for o in items if o.get("fechaCreacion", "") >= f"{fecha_desde}T00:00:00Z"]
            if fecha_hasta:
                items = [o for o in items if o.get("fechaCreacion", "") <= f"{fecha_hasta}T23:59:59Z"]

        if tecnico_filtro:
            items = [o for o in items if o.get("tecnicoId") == tecnico_filtro]

        return build_response(200, items, "Órdenes consultadas")

    return build_response(403, None, "Rol no autorizado", "FORBIDDEN")


def handle_get_orden(orden_id, user):
    res = t_ordenes.get_item(Key={"ordenId": orden_id})
    orden = res.get("Item")
    if not orden:
        return build_response(404, None, "Orden no encontrada", "ORDER_NOT_FOUND")

    if user["rol"] == "tecnico" and orden.get("tecnicoId") != user["usuarioId"]:
        return build_response(403, None, "No tiene permisos para ver esta orden", "FORBIDDEN")

    hist_res = t_historial.query(KeyConditionExpression=Key("ordenId").eq(orden_id))
    orden["historial"] = hist_res.get("Items", [])
    return build_response(200, orden, "Detalle de orden obtenido")


def handle_create_orden(event, user):
    if user["rol"] != "supervisor":
        return build_response(403, None, "Solo el supervisor puede crear órdenes", "FORBIDDEN")

    data = parse_body(event)
    titulo = (data.get("titulo") or "").strip()
    descripcion = (data.get("descripcion") or "").strip()
    fecha_programada = (data.get("fechaProgramada") or "").strip()

    if not titulo or not descripcion or not fecha_programada:
        return build_response(
            400,
            None,
            "Los campos titulo, descripcion y fechaProgramada son obligatorios",
            "VALIDATION_ERROR",
        )

    now = now_iso()
    orden_id = f"OT-{uuid.uuid4().hex[:6].upper()}"
    item = {
        "ordenId": orden_id,
        "titulo": titulo,
        "descripcion": descripcion,
        "fechaCreacion": now,
        "fechaProgramada": fecha_programada,
        "prioridad": (data.get("prioridad") or "MEDIA").upper(),
        "supervisorId": user["usuarioId"],
        "estado": "PENDIENTE",
        "fechaActualizacion": now,
    }

    t_ordenes.put_item(Item=item)
    registrar_historial(orden_id, "NUEVA", "PENDIENTE", user["usuarioId"], "Orden creada")
    return build_response(201, item, "Orden creada correctamente")


def handle_assign_orden(event, orden_id, user):
    if user["rol"] != "supervisor":
        return build_response(403, None, "Solo el supervisor puede asignar órdenes", "FORBIDDEN")

    data = parse_body(event)
    tecnico_id = (data.get("tecnicoId") or "").strip()
    if not tecnico_id:
        return build_response(400, None, "El campo tecnicoId es obligatorio", "VALIDATION_ERROR")

    tec_res = t_usuarios.get_item(Key={"usuarioId": tecnico_id})
    tecnico = tec_res.get("Item")
    if not tecnico or tecnico.get("rol") != "tecnico":
        return build_response(400, None, "El técnico indicado no existe o no tiene rol tecnico", "INVALID_TECHNICIAN")

    ord_res = t_ordenes.get_item(Key={"ordenId": orden_id})
    orden = ord_res.get("Item")
    if not orden:
        return build_response(404, None, "Orden no encontrada", "ORDER_NOT_FOUND")

    estado_actual = orden["estado"]
    if estado_actual in {"COMPLETADA", "CANCELADA"}:
        return build_response(400, None, "No se puede asignar una orden cerrada", "INVALID_TRANSITION")

    nuevo_estado = "ASIGNADA" if estado_actual == "PENDIENTE" else estado_actual
    now = now_iso()

    updated = t_ordenes.update_item(
        Key={"ordenId": orden_id},
        UpdateExpression="SET tecnicoId = :t, estado = :e, fechaAsignacion = :fa, fechaActualizacion = :fu",
        ExpressionAttributeValues={
            ":t": tecnico_id,
            ":e": nuevo_estado,
            ":fa": now,
            ":fu": now,
        },
        ReturnValues="ALL_NEW",
    )["Attributes"]

    registrar_historial(
        orden_id, estado_actual, nuevo_estado, user["usuarioId"], f"Asignada a {tecnico['nombre']}"
    )
    return build_response(200, updated, "Orden asignada correctamente")


def handle_update_estado(event, orden_id, user):
    data = parse_body(event)
    nuevo_estado = (data.get("estado") or "").strip().upper()
    observacion = (data.get("observacion") or "").strip()

    if nuevo_estado not in ESTADOS_VALIDOS:
        return build_response(400, None, "Estado fuera de catálogo", "INVALID_STATUS")

    ord_res = t_ordenes.get_item(Key={"ordenId": orden_id})
    orden = ord_res.get("Item")
    if not orden:
        return build_response(404, None, "Orden no encontrada", "ORDER_NOT_FOUND")

    if user["rol"] == "tecnico" and orden.get("tecnicoId") != user["usuarioId"]:
        return build_response(403, None, "Solo el técnico asignado puede actualizar esta orden", "FORBIDDEN")

    estado_actual = orden["estado"]
    if nuevo_estado not in TRANSICIONES_VALIDAS.get(estado_actual, set()):
        return build_response(
            400,
            None,
            f"Transición no permitida de {estado_actual} a {nuevo_estado}",
            "INVALID_TRANSITION",
        )

    now = now_iso()
    updated = t_ordenes.update_item(
        Key={"ordenId": orden_id},
        UpdateExpression="SET estado = :e, fechaActualizacion = :fu",
        ExpressionAttributeValues={":e": nuevo_estado, ":fu": now},
        ReturnValues="ALL_NEW",
    )["Attributes"]

    registrar_historial(orden_id, estado_actual, nuevo_estado, user["usuarioId"], observacion)
    return build_response(200, updated, "Estado actualizado correctamente")


def seed_initial_users():
    """Carga inicial de usuarios desde la pestaña Probar de Lambda."""
    usuarios = [
        {
            "usuarioId": "SUP-001",
            "nombre": "Ing. Valdivia",
            "correo": "supervisor@casip.com.pe",
            "rol": "supervisor",
            "passwordHash": hash_password("Supervisor123*"),
            "activo": True,
        },
        {
            "usuarioId": "TEC-001",
            "nombre": "Carlos Rojas",
            "correo": "carlos.rojas@casip.com.pe",
            "rol": "tecnico",
            "passwordHash": hash_password("Tecnico123*"),
            "activo": True,
        },
    ]
    for u in usuarios:
        t_usuarios.put_item(Item=u)
    return {"seeded": [u["correo"] for u in usuarios]}


# ==========================================
# 4. ENRUTADOR PRINCIPAL (ENTRYPOINT)
# ==========================================
def lambda_handler(event, context):
    try:
        # Evento manual desde la consola de Lambda para poblar usuarios iniciales
        if event.get("action") == "seed_users":
            return seed_initial_users()

        # Soporte para preflight CORS
        http_method = event.get("requestContext", {}).get("http", {}).get("method", "")
        if http_method == "OPTIONS":
            return build_response(200, None, "OK")

        route_key = event.get("routeKey", "")
        path_params = event.get("pathParameters") or {}
        orden_id = path_params.get("ordenId") or path_params.get("id")

        if route_key == "POST /auth/login":
            return handle_login(event)

        # Validación obligatoria de JWT para todos los endpoints de /ordenes
        user = get_auth_user(event)
        if not user:
            return build_response(401, None, "Token inválido o ausente", "UNAUTHORIZED")

        if route_key == "GET /ordenes":
            return handle_list_ordenes(event, user)
        if route_key == "GET /ordenes/{ordenId}" and orden_id:
            return handle_get_orden(orden_id, user)
        if route_key == "POST /ordenes":
            return handle_create_orden(event, user)
        if route_key == "PATCH /ordenes/{ordenId}/asignacion" and orden_id:
            return handle_assign_orden(event, orden_id, user)
        if route_key == "PATCH /ordenes/{ordenId}/estado" and orden_id:
            return handle_update_estado(event, orden_id, user)

        return build_response(404, None, "Ruta no encontrada", "ROUTE_NOT_FOUND")

    except json.JSONDecodeError:
        return build_response(400, None, "JSON inválido en el cuerpo de la solicitud", "INVALID_JSON")
    except Exception as e:
        print(f"ERROR_INTERNO: {str(e)}")
        return build_response(500, None, "Error interno del servidor", "INTERNAL_ERROR")