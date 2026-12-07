-- Datos iniciales de ejemplo para probar el asistente de voz y los paneles web.
-- Nota: Docker ejecuta los archivos de /docker-entrypoint-initdb.d en orden
-- alfabetico (schema.sql -> seed.sql) solo al crear el volumen por primera vez.

-- Los nombres usan mayuscula inicial por palabra, segun espera el prompt del LLM.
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
    ('Limonada Natural', 45.00, 'Bebidas', 'Jugo de limon recien exprimido con agua natural o mineral y toque de hierbabuena.');
