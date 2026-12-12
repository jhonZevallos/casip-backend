# Contrato REST y Rutas — CASIP Backend (AWS)

## Información general
- **Servicio:** AWS API Gateway (HTTP API, payload v2.0, IPv4)
- **Nombre de la API:** `apiCasip`
- **Región:** `us-east-1`
- **Etapa:** `$default` (implementación automática)
- **URL Base:** `https://mqy73ash90.execute-api.us-east-1.amazonaws.com`
- **Formato:** JSON (`Content-Type: application/json`)
- **Autenticación:** Bearer Token JWT (`HS256`) en el header `Authorization: Bearer <token>` para todas las rutas de `/ordenes`.

---

## Estructura uniforme de respuesta

Todas las respuestas de la API siguen el siguiente formato:

```json
{
  "data": {},
  "message": "Descripción del resultado",
  "errorCode": null
}
```

### Códigos HTTP
| Código | Significado |
| :--- | :--- |
| `200` | Operación exitosa (incluye consultas sin resultados con `data: []`) |
| `201` | Recurso creado correctamente |
| `400` | Error de validación, JSON inválido o transición de estado no permitida |
| `401` | Credenciales inválidas, token ausente o expirado |
| `403` | Usuario autenticado sin permisos para la operación o recurso |
| `404` | Recurso o ruta no encontrada |
| `500` | Error interno del servidor (detalle registrado solo en CloudWatch) |

---

## Resumen de rutas

| Método | Ruta | HU | Roles permitidos | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/auth/login` | HU01 | Público | Autentica usuario y emite JWT |
| `GET` | `/ordenes` | HU02 / HU12 | `tecnico`, `supervisor` | Lista órdenes según rol y filtros |
| `GET` | `/ordenes/{ordenId}` | HU03 | `tecnico` (asignado), `supervisor` | Obtiene detalle de orden e historial |
| `POST` | `/ordenes` | HU09 | `supervisor` | Crea una nueva orden en estado `PENDIENTE` |
| `PATCH` | `/ordenes/{ordenId}/asignacion` | HU10 | `supervisor` | Asigna un técnico válido y pasa a `ASIGNADA` |
| `PATCH` | `/ordenes/{ordenId}/estado` | HU06 | `tecnico` (asignado), `supervisor` | Actualiza estado validando transición y registra historial |

---

## Detalle de endpoints

### 1. Iniciar sesión (`POST /auth/login`)
**Request:**
```json
{
  "correo": "supervisor@casip.com.pe",
  "password": "<password>"
}
```

**Response `200 OK`:**
```json
{
  "data": {
    "token": "<jwt_token>",
    "usuario": {
      "usuarioId": "SUP-001",
      "nombre": "Ing. Valdivia",
      "correo": "supervisor@casip.com.pe",
      "rol": "supervisor"
    }
  },
  "message": "Inicio de sesión exitoso",
  "errorCode": null
}
```
**Errores:** `400 VALIDATION_ERROR`, `401 AUTH_INVALID`.

---

### 2. Listar órdenes (`GET /ordenes`)
El comportamiento depende del rol contenido en el JWT:

- **Rol `tecnico` (HU02):** Devuelve únicamente las órdenes asignadas al `usuarioId` del token.
  - Query param opcional: `fecha` (`yyyy-MM-dd`, filtra por prefijo de `fechaProgramada`).
  - Ejemplo: `GET /ordenes?fecha=2026-12-03`
- **Rol `supervisor` (HU12):** Devuelve todas las órdenes con filtros opcionales.
  - Query params opcionales: `estado`, `fechaDesde` (`yyyy-MM-dd`), `fechaHasta` (`yyyy-MM-dd`), `tecnicoId`.
  - Ejemplo: `GET /ordenes?estado=ASIGNADA&tecnicoId=TEC-001`

**Response `200 OK`:**
```json
{
  "data": [
    {
      "ordenId": "OT-A1B2C3",
      "titulo": "Mantenimiento preventivo Chiller",
      "descripcion": "Limpieza de serpentines y medición de presiones R410A",
      "fechaCreacion": "2026-12-03T15:00:00Z",
      "fechaProgramada": "2026-12-03",
      "prioridad": "ALTA",
      "supervisorId": "SUP-001",
      "tecnicoId": "TEC-001",
      "estado": "ASIGNADA",
      "fechaAsignacion": "2026-12-03T15:05:00Z",
      "fechaActualizacion": "2026-12-03T15:05:00Z"
    }
  ],
  "message": "Órdenes consultadas",
  "errorCode": null
}
```
**Errores:** `400 INVALID_STATUS`, `401 UNAUTHORIZED`, `403 FORBIDDEN`.

---

### 3. Ver detalle de orden (`GET /ordenes/{ordenId}`)
Devuelve los atributos de la orden junto con el arreglo `historial` ordenado cronológicamente. Un técnico solo puede consultar órdenes que tenga asignadas.

**Response `200 OK`:**
```json
{
  "data": {
    "ordenId": "OT-A1B2C3",
    "titulo": "Mantenimiento preventivo Chiller",
    "estado": "EN_PROCESO",
    "historial": [
      {
        "ordenId": "OT-A1B2C3",
        "fechaCambioHistorial": "2026-12-03T15:00:00Z#<uuid>",
        "historialId": "<uuid>",
        "estadoAnterior": "NUEVA",
        "estadoNuevo": "PENDIENTE",
        "cambiadoPor": "SUP-001",
        "fechaCambio": "2026-12-03T15:00:00Z",
        "observacion": "Orden creada"
      }
    ]
  },
  "message": "Detalle de orden obtenido",
  "errorCode": null
}
```
**Errores:** `401 UNAUTHORIZED`, `403 FORBIDDEN`, `404 ORDER_NOT_FOUND`.

---

### 4. Crear orden (`POST /ordenes`)
Restringido a `supervisor`. Campos obligatorios: `titulo`, `descripcion`, `fechaProgramada`.

**Request:**
```json
{
  "titulo": "Mantenimiento preventivo Chiller",
  "descripcion": "Limpieza de serpentines y medición de presiones R410A",
  "fechaProgramada": "2026-12-03",
  "prioridad": "ALTA"
}
```

**Response `201 Created`:** Devuelve la orden creada en estado `PENDIENTE` (sin `tecnicoId`) y registra el primer evento en `CASIP_HistorialEstado`.
**Errores:** `400 VALIDATION_ERROR`, `401 UNAUTHORIZED`, `403 FORBIDDEN`.

---

### 5. Asignar orden (`PATCH /ordenes/{ordenId}/asignacion`)
Restringido a `supervisor`. Valida que el técnico exista en `CASIP_Usuarios` con rol `tecnico` y que la orden no esté cerrada (`COMPLETADA` o `CANCELADA`).

**Request:**
```json
{
  "tecnicoId": "TEC-001"
}
```

**Response `200 OK`:** Devuelve la orden actualizada con `tecnicoId`, `fechaAsignacion` y estado `ASIGNADA` (si estaba en `PENDIENTE`), registrando el evento en historial.
**Errores:** `400 VALIDATION_ERROR`, `400 INVALID_TECHNICIAN`, `400 INVALID_TRANSITION`, `401 UNAUTHORIZED`, `403 FORBIDDEN`, `404 ORDER_NOT_FOUND`.

---

### 6. Actualizar estado (`PATCH /ordenes/{ordenId}/estado`)
Permite al técnico asignado (o supervisor) avanzar el estado de la orden siguiendo la máquina de estados permitida.

**Request:**
```json
{
  "estado": "EN_PROCESO",
  "observacion": "Técnico en sitio iniciando atención"
}
```

**Catálogo y transiciones válidas:**
| Estado actual | Transiciones permitidas |
| :--- | :--- |
| `PENDIENTE` | `ASIGNADA`, `CANCELADA` |
| `ASIGNADA` | `EN_PROCESO`, `CANCELADA` |
| `EN_PROCESO` | `COMPLETADA`, `CANCELADA` |
| `COMPLETADA` | *(Ninguna — estado final)* |
| `CANCELADA` | *(Ninguna — estado final)* |

**Response `200 OK`:** Devuelve la orden actualizada y registra el cambio en `CASIP_HistorialEstado`.
**Errores:** `400 INVALID_STATUS`, `400 INVALID_TRANSITION`, `401 UNAUTHORIZED`, `403 FORBIDDEN`, `404 ORDER_NOT_FOUND`.