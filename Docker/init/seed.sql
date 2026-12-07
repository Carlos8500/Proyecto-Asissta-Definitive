-- Datos iniciales de ejemplo para probar el asistente de voz y los paneles web.
-- Nota: Docker ejecuta los archivos de /docker-entrypoint-initdb.d en orden
-- alfabetico (schema.sql -> seed.sql) solo al crear el volumen por primera vez.

-- ============================================================
-- 1. USUARIOS DE PRUEBA LOCAL (CUENTAS DEMO PARA EVALUACION)
--    Contrasena Administrador demo: AsisstaAdmin2026!
--    Contrasena Colaborador demo:   AsisstaColab2026!
--    Cambia o elimina estas cuentas antes de usar en produccion real.
-- ============================================================
INSERT INTO usuarios (nombre, correo, password_hash, rol, logo_url, email_verificado) VALUES
    (
        'Administrador Demo',
        'admin@asissta.demo',
        'scrypt:32768:8:1$ApLPDg5GUc8EOOYQ$6a76a04b9bd0df6d3727151d145e9680c31ba56b5a1e860e8f4d8b21c5f2a20350176818e0a8106db60e0a246f052d71fa19fa06b0572f78fe971e76bb794895',
        'ADMINISTRADOR',
        '/static/avatars/avatar-astronauta.jpg',
        TRUE
    ),
    (
        'Sofía Ramírez',
        'colaborador@asissta.demo',
        'scrypt:32768:8:1$1P18EJhAjpoPHBIU$0fc25c23d36a4bf673106486fbc1710b92af3168bd7e2906113924e96cc81f42185715523dca5075bcfdf27a51ffd0dcde1247e39cad06e51ea841421ac08e76',
        'COLABORADOR',
        NULL,
        TRUE
    )
ON CONFLICT (correo) DO NOTHING;

-- ============================================================
-- 2. CATEGORIAS Y PRODUCTOS DEL MENU
--    Nombres con mayuscula inicial por palabra, segun el prompt del LLM.
-- ============================================================
INSERT INTO categorias (nombre) VALUES
    ('Pizzas'),
    ('Hamburguesas'),
    ('Entradas'),
    ('Bebidas'),
    ('Postres'),
    ('Otro')
ON CONFLICT (nombre) DO NOTHING;

INSERT INTO productos (nombre, precio, categoria, descripcion) VALUES
    ('Pizza Pepperoni', 189.00, 'Pizzas', 'Masa artesanal con salsa de tomate de la casa, queso mozzarella fundido y pepperoni crujiente.'),
    ('Pizza Hawaiana', 179.00, 'Pizzas', 'Salsa de tomate, queso mozzarella, jamon horneado y trozos de pina dulce.'),
    ('Pizza Margarita', 165.00, 'Pizzas', 'Salsa pomodoro, mozzarella fresca, rodajas de jitomate y hojas de albahaca.'),
    ('Pizza Cuatro Quesos', 199.00, 'Pizzas', 'Mezcla cremosa de mozzarella, parmesano, gorgonzola y queso gouda.'),
    ('Hamburguesa Clasica', 145.00, 'Hamburguesas', 'Carne de res 180g a la parrilla, queso cheddar, lechuga, jitomate y aderezo especial.'),
    ('Papas A La Francesa', 65.00, 'Entradas', 'Papas corte clasico recien fritas con un toque de sal de mar y especias.'),
    ('Alitas Bbq', 135.00, 'Entradas', 'Orden de alitas crujientes banadas en salsa BBQ ahumada de la casa.'),
    ('Refresco Cola', 35.00, 'Bebidas', 'Refresco de cola bien frio de 355 ml.'),
    ('Agua Mineral', 30.00, 'Bebidas', 'Agua mineral natural con gas de 355 ml.'),
    ('Limonada Natural', 45.00, 'Bebidas', 'Jugo de limon recien exprimido con agua natural o mineral y toque de hierbabuena.'),
    ('Mofin De Coco Con Avellana', 50.00, 'Postres', 'Pan casero horneado con coco rallado y avellana.');

-- ============================================================
-- 3. CLIENTES, CORTES DE CAJA Y PEDIDOS DE DEMOSTRACION
-- ============================================================
INSERT INTO clientes (nombre, telefono) VALUES
    ('María González', '+529981234501'),
    ('Luis Hernández', '+529981234502'),
    ('Ana Martínez', '+529981234503'),
    ('Diego López', '+529981234504');

INSERT INTO cortes_caja (usuario_id, usuario_nombre, total_pedidos, total_ventas, total_restaurante, total_domicilio, efectivo_contado, diferencia, notas) VALUES
    (1, 'Administrador Demo', 2, 419.00, 165.00, 254.00, 419.00, 0.00, 'Cierre de prueba turno vespertino');

INSERT INTO pedidos (fecha, tipo_entrega, modalidad_restaurante, total, estado, cliente_id, corte_id) VALUES
    (CURRENT_TIMESTAMP - INTERVAL '2 days', 'RESTAURANTE', 'COMER_AQUI', 165.00, 'TERMINADO', 1, 1),
    (CURRENT_TIMESTAMP - INTERVAL '1 day', 'DOMICILIO', NULL, 254.00, 'TERMINADO', 2, 1),
    (CURRENT_TIMESTAMP - INTERVAL '3 hours', 'RESTAURANTE', 'PARA_LLEVAR', 210.00, 'TERMINADO', 3, NULL),
    (CURRENT_TIMESTAMP - INTERVAL '45 minutes', 'DOMICILIO', NULL, 234.00, 'TOMADO', 4, NULL),
    (CURRENT_TIMESTAMP - INTERVAL '10 minutes', 'RESTAURANTE', 'COMER_AQUI', 189.00, 'PENDIENTE', 1, NULL);

INSERT INTO envios_domicilio (pedido_id, cliente_id, direccion, referencias, ciudad, codigo_postal) VALUES
    (2, 2, 'Av. Tulum #245, SM 15', 'Portón gris frente al parque', 'Cancún', '77500'),
    (4, 4, 'Calle Cedro #18, SM 23', 'Casa blanca de dos pisos', 'Cancún', '77500');

INSERT INTO detalle_pedido (pedido_id, producto_id, cantidad, precio_unitario) VALUES
    (1, 3, 1, 165.00),
    (2, 1, 1, 189.00),
    (2, 6, 1, 65.00),
    (3, 5, 1, 145.00),
    (3, 6, 1, 65.00),
    (4, 2, 1, 179.00),
    (4, 8, 1, 35.00),
    (4, 9, 1, 20.00),
    (5, 1, 1, 189.00);
