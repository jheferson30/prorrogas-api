-- Esquema de la base de datos "prorrogas". Se aplica solo al arrancar la API (es idempotente).

-- Zonas y el centro médico que va en el preaviso
CREATE TABLE IF NOT EXISTS zonas (
    id        SERIAL PRIMARY KEY,
    zona      TEXT NOT NULL,
    centro    TEXT NOT NULL DEFAULT '',
    direccion TEXT NOT NULL DEFAULT '',
    horario   TEXT NOT NULL DEFAULT '',
    orden     INTEGER NOT NULL DEFAULT 0
);

-- Contratos en seguimiento (lo que alimenta la pantalla de Alertas)
CREATE TABLE IF NOT EXISTS seguimiento (
    cedula             TEXT PRIMARY KEY,           -- solo dígitos
    nombre             TEXT NOT NULL,
    zona               TEXT NOT NULL DEFAULT '',
    vence              DATE NOT NULL,              -- fecha de vencimiento vigente
    preaviso_entregado BOOLEAN NOT NULL DEFAULT FALSE,
    creado             TIMESTAMPTZ NOT NULL DEFAULT now(),
    actualizado        TIMESTAMPTZ NOT NULL DEFAULT now(),
    cargo              TEXT NOT NULL DEFAULT '',
    nro_contrato       INTEGER,                    -- número de contrato (prorroga N)
    ingreso            DATE                        -- fecha de inicio del contrato original
);
-- Columnas agregadas en versiones anteriores (idempotente)
ALTER TABLE seguimiento ADD COLUMN IF NOT EXISTS cargo        TEXT NOT NULL DEFAULT '';
ALTER TABLE seguimiento ADD COLUMN IF NOT EXISTS nro_contrato INTEGER;
ALTER TABLE seguimiento ADD COLUMN IF NOT EXISTS ingreso      DATE;
CREATE INDEX IF NOT EXISTS seguimiento_vence_idx ON seguimiento (vence);

-- Historial de documentos generados
CREATE TABLE IF NOT EXISTS prorrogas (
    id                BIGSERIAL PRIMARY KEY,
    cedula            TEXT NOT NULL,
    nombre            TEXT NOT NULL,
    zona              TEXT NOT NULL DEFAULT '',
    meses             INTEGER NOT NULL,
    inicio            DATE NOT NULL,
    nuevo_vencimiento DATE NOT NULL,
    fecha_preaviso    DATE NOT NULL,
    generado          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX  IF NOT EXISTS prorrogas_cedula_idx ON prorrogas (cedula);
-- Restricción de unicidad para evitar registros duplicados (idempotente)
-- Primero elimina duplicados dejando solo la fila más reciente por (cedula, nuevo_vencimiento)
DELETE FROM prorrogas p1
USING prorrogas p2
WHERE p1.id < p2.id
  AND p1.cedula = p2.cedula
  AND p1.nuevo_vencimiento = p2.nuevo_vencimiento;
-- Luego crea el constraint si no existe
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'prorrogas_cedula_venc_uniq'
    ) THEN
        ALTER TABLE prorrogas
            ADD CONSTRAINT prorrogas_cedula_venc_uniq
            UNIQUE (cedula, nuevo_vencimiento);
    END IF;
END$$;
