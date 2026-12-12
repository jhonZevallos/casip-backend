# CASIP Backend — Gestión de Técnicos de Campo (AWS Serverless)

Backend serverless desarrollado en **AWS** para la aplicación móvil Android de gestión de órdenes de trabajo de técnicos de campo de **CASIP Corporación S.A.** (Curso: Plataformas Móviles y Análisis Cloud — 1FIS0276).

---

## Arquitectura final (D-03)

```text
Android (Kotlin / Retrofit)
        │ HTTPS / REST (JWT Bearer)
        ▼
AWS API Gateway (HTTP API v2.0 - apiCasip)
        │
        ▼
AWS Lambda (Python - funCasip) ──► AWS CloudWatch Logs
        │
        ├──► DynamoDB: CASIP_Usuarios (GSI: correo-index)
        ├──► DynamoDB: CASIP_Ordenes (GSIs: tecnicoId-fechaProgramada, estado-fechaCreacion)
        └──► DynamoDB: CASIP_HistorialEstado
```

> **Nota de migración:** La arquitectura inicial basada en Spring Boot y Firebase Firestore fue retirada como backend final; sus reglas de negocio fueron auditadas y migradas a la arquitectura nativa de AWS (`API Gateway + Lambda + DynamoDB`).

---

## Decisiones técnicas implementadas

- **D-03 (Arquitectura única):** Backend 100% serverless en AWS (`us-east-1`), eliminando arquitecturas híbridas.
- **D-04 (Runtime de Lambda):** **Python** (`boto3` + biblioteca estándar), sin dependencias externas ni Layers para minimizar el arranque en frío.
- **D-05 (Autenticación y autorización):** Tokens **JWT (`HS256`)** emitidos por `POST /auth/login`, contraseñas almacenadas con **PBKDF2-HMAC-SHA256** (100,000 iteraciones + salt aleatorio) y control de acceso por rol (`supervisor` / `tecnico`) en cada endpoint.

---

## Alcance funcional implementado (Flujo L1)

| HU | Nombre | Endpoint |
| :--- | :--- | :--- |
| **HU01** | Iniciar sesión | `POST /auth/login` |
| **HU02** | Ver órdenes del día (Técnico) | `GET /ordenes?fecha=yyyy-MM-dd` |
| **HU03** | Ver detalle de orden e historial | `GET /ordenes/{ordenId}` |
| **HU06** | Actualizar estado con trazabilidad | `PATCH /ordenes/{ordenId}/estado` |
| **HU09** | Crear orden de trabajo (Supervisor) | `POST /ordenes` |
| **HU10** | Asignar orden a técnico (Supervisor) | `PATCH /ordenes/{ordenId}/asignacion` |
| **HU12** | Consultar y filtrar órdenes (Supervisor) | `GET /ordenes?estado=...&tecnicoId=...` |

---

## Estructura del repositorio

```text
casip-backend/
├── lambda/
│   └── lambda_function.py      # Handler unificado de AWS Lambda (funCasip)
├── api/
│   └── rutas_y_contrato.md     # Especificación REST, payloads y códigos HTTP
├── database/
│   └── modelo_dynamodb.md      # Modelo físico, claves, GSI y patrones PA01–PA07
├── postman/                    # Colección y environment (sin secretos)
├── deployment/
│   └── instrucciones.md        # Guía paso a paso de despliegue en AWS
├── .gitignore
└── README.md
```

---

## Variables de entorno (AWS Lambda)

| Variable | Requerida | Descripción |
| :--- | :--- | :--- |
| `JWT_SECRET` | Sí | Clave secreta para firmar y verificar tokens JWT (configurada solo en AWS) |
| `USUARIOS_TABLE` | No | Nombre de tabla de usuarios (default: `CASIP_Usuarios`) |
| `ORDENES_TABLE` | No | Nombre de tabla de órdenes (default: `CASIP_Ordenes`) |
| `HISTORIAL_TABLE` | No | Nombre de tabla de historial (default: `CASIP_HistorialEstado`) |
| `JWT_EXP_SECONDS` | No | Expiración del token en segundos (default: `28800` / 8 horas) |

---

## Seguridad y buenas prácticas

- Sin credenciales, claves AWS, archivos `.env` ni `serviceAccountKey.json` versionados en el repositorio.
- Contraseñas hasheadas con salt en DynamoDB; respuestas de error sin trazas internas.
- Comunicación sobre HTTPS y permisos gestionados mediante rol IAM.

---

## Documentación complementaria

- **Contrato REST:** [`api/rutas_y_contrato.md`](api/rutas_y_contrato.md)
- **Modelo DynamoDB:** [`database/modelo_dynamodb.md`](database/modelo_dynamodb.md)
- **Guía de despliegue:** [`deployment/instrucciones.md`](deployment/instrucciones.md)