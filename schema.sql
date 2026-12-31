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
ALTER TABLE seguimiento ADD COLUMN IF NOT EXISTS firmada       BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE seguimiento ADD COLUMN IF NOT EXISTS fecha_firmada TIMESTAMPTZ;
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

-- =====================================================================
-- BLOQUE F: tabla clientes (cajas de compensación, usuarios)
-- =====================================================================
CREATE TABLE IF NOT EXISTS clientes (
    id               SERIAL PRIMARY KEY,
    nombre_corto     TEXT NOT NULL,
    nombre_completo  TEXT NOT NULL DEFAULT '',
    nro_contrato     TEXT NOT NULL DEFAULT '',
    direccion        TEXT NOT NULL DEFAULT '',
    ciudad           TEXT NOT NULL DEFAULT '',
    orden            INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS clientes_ciudad_idx ON clientes (ciudad);

-- Datos iniciales si la tabla está vacía
DO $$
BEGIN
    IF (SELECT count(*) FROM clientes) = 0 THEN
        INSERT INTO clientes (nombre_corto, nombre_completo, nro_contrato, direccion, ciudad, orden) VALUES
        ('Colsubsidio', 'CAJA COLOMBIANA DE SUBSIDIO FAMILIAR "COLSUBSIDIO"', '100-218', 'AV. CALLE 26 NO. 69B-70 BOGOTÁ', 'Girardot', 0),
        ('VISE LTDA',   'VIGILANCIA Y SEGURIDAD LIMITADA VISE LTDA',           '',        'AV.30 NO. 7A-41 B/ LA MAGDALENA', 'Girardot', 1);
    END IF;
END$$;

-- Fuente única de datos del trabajador
CREATE TABLE IF NOT EXISTS funcionarios (
    cedula          TEXT PRIMARY KEY,
    nombre          TEXT NOT NULL,
    cargo           TEXT NOT NULL DEFAULT '',
    zona            TEXT NOT NULL DEFAULT '',
    fecha_ingreso   DATE,
    tipo_contrato   TEXT NOT NULL DEFAULT 'F',  -- F=fijo, I=indefinido, L=labor
    activo          BOOLEAN NOT NULL DEFAULT TRUE,
    creado          TIMESTAMPTZ NOT NULL DEFAULT now(),
    actualizado     TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE funcionarios ADD COLUMN IF NOT EXISTS direccion       TEXT NOT NULL DEFAULT '';
ALTER TABLE funcionarios ADD COLUMN IF NOT EXISTS correo          TEXT NOT NULL DEFAULT '';
ALTER TABLE funcionarios ADD COLUMN IF NOT EXISTS salario         TEXT NOT NULL DEFAULT '';
ALTER TABLE funcionarios ADD COLUMN IF NOT EXISTS fecha_nacimiento DATE;
ALTER TABLE funcionarios ADD COLUMN IF NOT EXISTS lugar_nacimiento TEXT NOT NULL DEFAULT '';
ALTER TABLE funcionarios ADD COLUMN IF NOT EXISTS duracion_contrato INTEGER;
CREATE INDEX IF NOT EXISTS funcionarios_zona_idx    ON funcionarios (zona);
CREATE INDEX IF NOT EXISTS funcionarios_activo_idx  ON funcionarios (activo);

-- Una fila por evento contractual
-- numero_evento: 0=contrato inicial, 1=primera prorroga, 2=segunda, etc.
-- tipo: 'contrato_inicial' | 'prorroga' | 'contrato_1_ano'
CREATE TABLE IF NOT EXISTS contratos_prorrogas (
    id              BIGSERIAL PRIMARY KEY,
    cedula          TEXT NOT NULL,
    numero_evento   INTEGER NOT NULL DEFAULT 0,
    tipo            TEXT NOT NULL DEFAULT 'prorroga',
    fecha_inicio    DATE NOT NULL,
    fecha_fin       DATE NOT NULL,
    duracion_meses  INTEGER NOT NULL,
    nro_contrato    INTEGER,
    preaviso_entregado BOOLEAN NOT NULL DEFAULT FALSE,
    creado_en       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT contratos_cedula_fin_uniq UNIQUE (cedula, fecha_fin)
);
CREATE INDEX IF NOT EXISTS contratos_cedula_idx    ON contratos_prorrogas (cedula);
CREATE INDEX IF NOT EXISTS contratos_fecha_fin_idx ON contratos_prorrogas (fecha_fin);

-- Migrar datos existentes de seguimiento → funcionarios (idempotente)
INSERT INTO funcionarios (cedula, nombre, cargo, zona, fecha_ingreso, tipo_contrato, activo)
SELECT
    s.cedula,
    s.nombre,
    s.cargo,
    s.zona,
    s.ingreso,
    'F',
    TRUE
FROM seguimiento s
ON CONFLICT (cedula) DO UPDATE SET
    nombre        = EXCLUDED.nombre,
    cargo         = EXCLUDED.cargo,
    zona          = EXCLUDED.zona,
    fecha_ingreso = EXCLUDED.fecha_ingreso,
    actualizado   = now();

-- Migrar historial de prorrogas → contratos_prorrogas (idempotente)
-- numero_evento se calcula como el orden cronológico por cédula
INSERT INTO contratos_prorrogas
    (cedula, numero_evento, tipo, fecha_inicio, fecha_fin, duracion_meses, nro_contrato)
SELECT
    p.cedula,
    ROW_NUMBER() OVER (PARTITION BY p.cedula ORDER BY p.inicio) - 1 AS numero_evento,
    'prorroga'   AS tipo,
    p.inicio     AS fecha_inicio,
    p.nuevo_vencimiento AS fecha_fin,
    p.meses      AS duracion_meses,
    s.nro_contrato
FROM prorrogas p
LEFT JOIN seguimiento s ON s.cedula = p.cedula
ON CONFLICT (cedula, fecha_fin) DO NOTHING;

-- Normalizar zonas existentes a mayúsculas sin tildes (idempotente)
UPDATE zonas SET zona = upper(translate(zona,
    'áéíóúàèìòùäëïöüâêîôûãõñÁÉÍÓÚÀÈÌÒÙÄËÏÖÜÂÊÎÔÛÃÕÑ',
    'AEIOUAEIOUAEIOUAEIOUAONAEIOAEIOUAEIOUAEIOUAON'));
UPDATE seguimiento SET zona = upper(translate(zona,
    'áéíóúàèìòùäëïöüâêîôûãõñÁÉÍÓÚÀÈÌÒÙÄËÏÖÜÂÊÎÔÛÃÕÑ',
    'AEIOUAEIOUAEIOUAEIOUAONAEIOAEIOUAEIOUAEIOUAON'));
UPDATE funcionarios SET zona = upper(translate(zona,
    'áéíóúàèìòùäëïöüâêîôûãõñÁÉÍÓÚÀÈÌÒÙÄËÏÖÜÂÊÎÔÛÃÕÑ',
    'AEIOUAEIOUAEIOUAEIOUAONAEIOAEIOUAEIOUAEIOUAON'));
