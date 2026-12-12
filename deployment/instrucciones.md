# Guía de Despliegue — CASIP Backend en AWS

Todas las operaciones deben ejecutarse en la misma región: **`us-east-1`** (EE. UU. Este - Norte de Virginia).

---

## Paso 1: Crear tablas e índices en Amazon DynamoDB

1. Abrir la consola de **DynamoDB → Tablas → Crear tabla** y crear las tres tablas con configuración predeterminada:
   - `CASIP_Usuarios` — PK: `usuarioId` (`String`)
   - `CASIP_Ordenes` — PK: `ordenId` (`String`)
   - `CASIP_HistorialEstado` — PK: `ordenId` (`String`), SK: `fechaCambioHistorial` (`String`)
2. Esperar a que las tablas estén en estado **Activo** y agregar los GSI desde la pestaña **Índices** (proyección **Todos / ALL**):
   - En `CASIP_Usuarios`: `correo-index` (PK: `correo`)
   - En `CASIP_Ordenes`: `tecnicoId-fechaProgramada-index` (PK: `tecnicoId`, SK: `fechaProgramada`)
   - En `CASIP_Ordenes` *(cuando el anterior esté Activo)*: `estado-fechaCreacion-index` (PK: `estado`, SK: `fechaCreacion`)

---

## Paso 2: Crear y configurar la función AWS Lambda

1. Ir a **AWS Lambda → Crear función → Crear desde cero**:
   - **Nombre:** `funCasip`
   - **Runtime:** `Python 3.12` o `Python 3.14`
   - **Arquitectura:** `x86_64`
   - **Rol de ejecución:** Seleccionar **`LabRole`** (en AWS Academy) o un rol personalizado con permisos sobre las tablas `CASIP_*`, sus `/index/*` y CloudWatch Logs.
2. Copiar el contenido de `lambda/lambda_function.py` en el editor de Lambda y presionar **Deploy**.
3. En **Configuración → Configuración general → Editar**, cambiar el **Tiempo de espera (Timeout)** a **`15 s`** y guardar.
4. En **Configuración → Variables de entorno → Editar**, agregar:
   - `JWT_SECRET`: `<cadena-secreta-larga-y-aleatoria>` *(no subir al repositorio)*
   - *(Opcionales, usan estos valores por defecto)* `USUARIOS_TABLE=CASIP_Usuarios`, `ORDENES_TABLE=CASIP_Ordenes`, `HISTORIAL_TABLE=CASIP_HistorialEstado`, `JWT_EXP_SECONDS=28800`.

### Política IAM de referencia (entorno productivo / mínimo privilegio)
Si se despliega fuera de AWS Academy, adjuntar al rol de `funCasip` los permisos `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `Query` y `Scan` restringidos a:
- `arn:aws:dynamodb:us-east-1:<ACCOUNT_ID>:table/CASIP_*`
- `arn:aws:dynamodb:us-east-1:<ACCOUNT_ID>:table/CASIP_*/index/*`
- Además de la política gestionada `AWSLambdaBasicExecutionRole` para CloudWatch Logs.

---

## Paso 3: Carga inicial de usuarios (`seed_users`)

1. Confirmar que las 3 tablas y los 3 GSI estén en estado **Activo**.
2. En la pestaña **Probar (Test)** de `funCasip`, crear un evento con el siguiente JSON y ejecutarlo una sola vez:
   ```json
   {
     "action": "seed_users"
   }
   ```
3. Verificar que devuelva `{"seeded": ["supervisor@casip.com.pe", "carlos.rojas@casip.com.pe"]}` y confirmar los registros con `passwordHash` en `CASIP_Usuarios`.

---

## Paso 4: Configurar AWS API Gateway (HTTP API)

1. Ir a **API Gateway → Crear API → API HTTP → Compilar**.
2. Configurar:
   - **Nombre:** `apiCasip`
   - **Dirección IP:** `IPv4`
   - **Integración:** Lambda (`us-east-1`, función `funCasip`, versión `2.0`).
3. Crear exactamente las 6 rutas apuntando a `funCasip`:
   - `POST /auth/login`
   - `GET /ordenes`
   - `GET /ordenes/{ordenId}`
   - `POST /ordenes`
   - `PATCH /ordenes/{ordenId}/asignacion`
   - `PATCH /ordenes/{ordenId}/estado`
4. Mantener la etapa `$default` con **Implementación automática** activada y finalizar en **Crear**.
5. Copiar la **URL de invocación** generada.

---

## Paso 5: Validación y monitoreo

1. Importar la colección y el environment de la carpeta `postman/` en Postman.
2. Configurar `baseUrl` con la URL de invocación de API Gateway y ejecutar el flujo completo (Login Supervisor → Crear → Asignar → Login Técnico → Listar → Actualizar Estado → Detalle/Historial → Filtros Supervisor + pruebas negativas `401`, `403`, `404`, `400`).
3. Verificar los logs de ejecución en **CloudWatch → Grupos de registros → `/aws/lambda/funCasip`**.