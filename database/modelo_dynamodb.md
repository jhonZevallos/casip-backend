# Modelo Físico de Datos — Amazon DynamoDB

- **Región:** `us-east-1`
- **Enfoque:** Diseño orientado a patrones de acceso (PA01–PA07) para el flujo L1 de CASIP.
- **Formato de fechas:** ISO 8601 en UTC (`yyyy-MM-ddTHH:mm:ssZ`) para marcas de tiempo y `yyyy-MM-dd` para `fechaProgramada` y filtros.

---

## 1. Tablas y claves

### `CASIP_Usuarios`
Almacena los perfiles de técnicos y supervisores habilitados en la plataforma.

- **Clave de partición (PK):** `usuarioId` (`String`)
- **Clave de ordenación (SK):** *(Ninguna)*
- **Índice Secundario Global (GSI):**
  - Nombre: `correo-index`
  - PK: `correo` (`String`) | SK: *(Ninguna)*
  - Proyección: `ALL`
- **Atributos:**
  - `usuarioId` (`String`): identificador único (ej. `SUP-001`, `TEC-001`).
  - `nombre` (`String`): nombre completo del usuario.
  - `correo` (`String`): correo corporativo normalizado en minúsculas.
  - `rol` (`String`): `supervisor` | `tecnico`.
  - `activo` (`Boolean`): habilitación de acceso.
  - `passwordHash` (`String`): hash en formato `pbkdf2_sha256$<iteraciones>$<salt>$<hash_hex>` (nunca texto plano).

---

### `CASIP_Ordenes`
Almacena las órdenes de trabajo de campo y su estado operativo actual.

- **Clave de partición (PK):** `ordenId` (`String`, ej. `OT-A1B2C3`)
- **Clave de ordenación (SK):** *(Ninguna)*
- **Índices Secundarios Globales (GSI):**
  1. **`tecnicoId-fechaProgramada-index`** (soporta HU02)
     - PK: `tecnicoId` (`String`) | SK: `fechaProgramada` (`String`)
     - Proyección: `ALL`
  2. **`estado-fechaCreacion-index`** (soporta HU12)
     - PK: `estado` (`String`) | SK: `fechaCreacion` (`String`)
     - Proyección: `ALL`
- **Atributos:**
  - `ordenId`, `titulo`, `descripcion`, `prioridad` (`ALTA` | `MEDIA` | `BAJA`), `supervisorId`, `estado`, `fechaCreacion`, `fechaProgramada`, `fechaActualizacion`.
  - `tecnicoId` y `fechaAsignacion`: se agregan al asignar la orden. *Nota técnica:* en estado `PENDIENTE` se omite `tecnicoId` porque DynamoDB no admite cadenas vacías en claves de GSI (índice disperso).

---

### `CASIP_HistorialEstado`
Registra la trazabilidad inmutable de cada creación, asignación o cambio de estado.

- **Clave de partición (PK):** `ordenId` (`String`)
- **Clave de ordenación (SK):** `fechaCambioHistorial` (`String`)
- **Índices Secundarios Globales (GSI):** *(Ninguno)*
- **Atributos:**
  - `ordenId` (`String`): referencia a la orden.
  - `fechaCambioHistorial` (`String`): clave compuesta `fechaCambio#historialId` (ej. `2026-12-03T15:00:00Z#550e8400...`) para garantizar orden cronológico y unicidad.
  - `historialId` (`String`): UUID del evento.
  - `estadoAnterior` (`String`): estado previo (`NUEVA` al crearse).
  - `estadoNuevo` (`String`): estado resultante.
  - `cambiadoPor` (`String`): `usuarioId` de quien realizó la acción.
  - `fechaCambio` (`String`): timestamp ISO 8601 UTC.
  - `observacion` (`String`): comentario operativo opcional.

---

## 2. Matriz de patrones de acceso

| Código | Necesidad de consulta | Tabla / Índice | Operación DynamoDB | HU |
| :--- | :--- | :--- | :--- | :--- |
| **PA01** | Buscar usuario por correo en login | `CASIP_Usuarios` / `correo-index` | `Query` | HU01 |
| **PA02** | Consultar detalle de orden por ID | `CASIP_Ordenes` / PK | `GetItem` | HU03 |
| **PA03** | Consultar órdenes de un técnico por fecha | `CASIP_Ordenes` / `tecnicoId-fechaProgramada-index` | `Query` (`begins_with`) | HU02 |
| **PA04** | Filtrar órdenes por estado y rango de fechas | `CASIP_Ordenes` / `estado-fechaCreacion-index` | `Query` (`between`/`gte`) | HU12 |
| **PA05** | Registrar nueva orden | `CASIP_Ordenes` | `PutItem` | HU09 |
| **PA06** | Asignar técnico o actualizar estado | `CASIP_Ordenes` | `UpdateItem` | HU10, HU06 |
| **PA07** | Consultar historial de estados de una orden | `CASIP_HistorialEstado` / PK | `Query` | HU06, HU03 |