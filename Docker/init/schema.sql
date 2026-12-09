-- =====================
-- TABLA DE USUARIOS (Login y Registro por rol)
-- =====================

CREATE TABLE usuarios (
    id SERIAL PRIMARY KEY,
    nombre VARCHAR(100) NOT NULL,
    correo VARCHAR(150) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    rol VARCHAR(20) NOT NULL
        CHECK (rol IN ('ADMINISTRADOR','COLABORADOR')),
    logo_url TEXT,
    logo_pos_x INT DEFAULT 50,
    logo_pos_y INT DEFAULT 50,
    logo_zoom INT DEFAULT 100,
    email_verificado BOOLEAN NOT NULL DEFAULT TRUE,
    codigo_verificacion VARCHAR(12),
    codigo_expira TIMESTAMP,
    reset_codigo VARCHAR(12),
    reset_expira TIMESTAMP,
    delete_codigo VARCHAR(12),
    delete_expira TIMESTAMP,
    tema_color VARCHAR(30) NOT NULL DEFAULT 'asissta',
    accesibilidad_json TEXT DEFAULT '{}',
    fecha_registro TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- =====================
-- TABLA DE CLIENTES
-- =====================

CREATE TABLE clientes (
    id SERIAL PRIMARY KEY,
    nombre VARCHAR(100) NOT NULL,
    telefono VARCHAR(20) NOT NULL
);

-- =====================
-- TABLA DE CATEGORÍAS DE ALIMENTOS
-- =====================

CREATE TABLE categorias (
    id SERIAL PRIMARY KEY,
    nombre VARCHAR(50) UNIQUE NOT NULL
);

-- =====================
-- TABLA DE PRODUCTOS
-- =====================

CREATE TABLE productos (
    id SERIAL PRIMARY KEY,
    nombre VARCHAR(100) NOT NULL,
    precio DECIMAL(10,2) NOT NULL,
    categoria VARCHAR(50),
    descripcion TEXT
);

-- =====================
-- CORTES DE CAJA (Solo Administrador)
-- =====================

CREATE TABLE cortes_caja (
    id SERIAL PRIMARY KEY,
    fecha_corte TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    usuario_id INT REFERENCES usuarios(id) ON DELETE SET NULL,
    usuario_nombre VARCHAR(100) NOT NULL,
    total_pedidos INT NOT NULL DEFAULT 0,
    total_ventas DECIMAL(10,2) NOT NULL DEFAULT 0,
    total_restaurante DECIMAL(10,2) NOT NULL DEFAULT 0,
    total_domicilio DECIMAL(10,2) NOT NULL DEFAULT 0,
    efectivo_contado DECIMAL(10,2),
    diferencia DECIMAL(10,2) DEFAULT 0,
    notas TEXT
);

-- =====================
-- PEDIDOS
-- =====================

CREATE TABLE pedidos (
    id SERIAL PRIMARY KEY,

    fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    tipo_entrega VARCHAR(20) NOT NULL
        CHECK (tipo_entrega IN ('DOMICILIO','RESTAURANTE')),

    modalidad_restaurante VARCHAR(20)
        CHECK (modalidad_restaurante IN ('PARA_LLEVAR','COMER_AQUI')),

    total DECIMAL(10,2) DEFAULT 0,

    estado VARCHAR(20) DEFAULT 'PENDIENTE',

    cliente_id INT
        REFERENCES clientes(id),

    corte_id INT
        REFERENCES cortes_caja(id)
        ON DELETE SET NULL,

    modificado_en TIMESTAMP
);

-- =====================
-- CONFIGURACIÓN DE FILTROS DEL PANEL (Administrador)
-- =====================

CREATE TABLE configuracion_filtros (
    clave VARCHAR(50) PRIMARY KEY,
    habilitado BOOLEAN NOT NULL DEFAULT TRUE
);

-- =====================
-- CONFIGURACIÓN DE NOTIFICACIONES SONORAS (Administrador)
-- =====================

CREATE TABLE configuracion_notificaciones (
    id INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    sonido_activo BOOLEAN NOT NULL DEFAULT TRUE,
    sonido_tipo VARCHAR(40) NOT NULL DEFAULT 'campana',
    volumen INT NOT NULL DEFAULT 85,
    duracion_segundos INT NOT NULL DEFAULT 5
);

INSERT INTO configuracion_notificaciones (id, sonido_activo, sonido_tipo, volumen, duracion_segundos)
VALUES (1, TRUE, 'campana', 85, 5)
ON CONFLICT (id) DO NOTHING;

-- =====================
-- ENVÍOS A DOMICILIO
-- Solo existe cuando tipo_entrega = DOMICILIO
-- =====================

CREATE TABLE envios_domicilio (
    id SERIAL PRIMARY KEY,

    pedido_id INT UNIQUE NOT NULL
        REFERENCES pedidos(id)
        ON DELETE CASCADE,

    cliente_id INT NOT NULL
        REFERENCES clientes(id),

    direccion TEXT NOT NULL,

    referencias TEXT,

    ciudad VARCHAR(100),

    codigo_postal VARCHAR(10)
);

-- =====================
-- DETALLE DEL PEDIDO
-- =====================

CREATE TABLE detalle_pedido (
    id SERIAL PRIMARY KEY,

    pedido_id INT NOT NULL
        REFERENCES pedidos(id)
        ON DELETE CASCADE,

    producto_id INT NOT NULL
        REFERENCES productos(id),

    cantidad INT NOT NULL,

    precio_unitario DECIMAL(10,2) NOT NULL
);