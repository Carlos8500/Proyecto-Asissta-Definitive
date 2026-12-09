import { createElement as h } from 'react';

export const faq = [
  [
    '¿Qué necesita el cliente para pedir?',
    'Solo marcar al número de tu negocio y hablar de forma natural en español o inglés. No necesita instalar aplicaciones ni llenar formularios.'
  ],
  [
    '¿Qué productos y precios ofrece la IA?',
    'Consulta directamente tu catálogo actualizado y cotiza siempre en Pesos Mexicanos (MXN), respetando disponibilidad y promociones.'
  ],
  [
    '¿Dónde revisa los pedidos mi equipo?',
    'En el Panel Web en tiempo real desde computadora, tablet o celular, con alertas sonoras configurables y estados claros de preparación.'
  ],
  [
    '¿Qué pasa si el cliente interrumpe o cambia su orden?',
    'Assista detecta interrupciones por voz de inmediato, escucha el cambio y actualiza el pedido automáticamente en el panel.'
  ]
];

const steps = [
  [
    '01',
    'Tu cliente llama',
    'Marca al número habitual del negocio sin esperas ni líneas ocupadas, incluso en horas pico.'
  ],
  [
    '02',
    'La IA conversa en ES/EN',
    'Atiende con voz natural, consulta tu menú real en Pesos MXN y confirma cantidades o dirección.'
  ],
  [
    '03',
    'Registro automático',
    'La orden se guarda al instante en PostgreSQL y dispara una alerta sonora en tu cocina o barra.'
  ],
  [
    '04',
    'Tu equipo prepara',
    'Desde PC, tablet o celular marcan el pedido como Tomado o Terminado con un solo toque.'
  ]
];

const showcaseTabs = [
  {
    id: 'video',
    label: 'Demo',
    caption: 'Mira cómo Assista convierte una llamada real en un pedido listo para preparar.'
  },
  {
    id: 'voz',
    label: 'Llamada IA',
    caption: 'Conversación bilingüe ES/EN con interrupción natural y precios en Pesos MXN.'
  },
  {
    id: 'panel',
    label: 'Panel en vivo',
    caption: 'Controla pedidos pendientes, tomados y terminados en tiempo real desde cualquier pantalla.'
  },
  {
    id: 'gestion',
    label: 'Móvil y Caja',
    caption: 'Gestiona tu menú, alertas sonoras y corte de caja desde PC, tablet o celular.'
  }
];

function IconPlay() {
  return h(
    'svg',
    { width: 16, height: 16, viewBox: '0 0 24 24', fill: 'currentColor', 'aria-hidden': true },
    h('path', { d: 'M8 5.14v14l11-7-11-7z' })
  );
}

function IconArrowRight() {
  return h(
    'svg',
    {
      width: 16,
      height: 16,
      viewBox: '0 0 24 24',
      fill: 'none',
      stroke: 'currentColor',
      strokeWidth: 2,
      strokeLinecap: 'round',
      strokeLinejoin: 'round',
      'aria-hidden': true
    },
    h('path', { d: 'M5 12h14' }),
    h('path', { d: 'm13 5 7 7-7 7' })
  );
}

export function Landing() {
  const waveBars = Array.from({ length: 34 }, (_, i) => {
    const pct = 18 + Math.round(Math.abs(Math.sin(i * 1.45) * Math.cos(i * 0.25)) * 78);
    return h('span', { key: i, style: { height: `${pct}%` } });
  });

  return h(
    'div',
    { className: 'page' },

    // Barra de navegación fija estilo minimalista
    h(
      'header',
      { className: 'topbar' },
      h(
        'div',
        { className: 'container topbar-inner' },
        h(
          'div',
          { className: 'topbar-left' },
          h(
            'a',
            { className: 'brand', href: '/' },
            h('img', { src: '/Logo-Assista.png', alt: 'Logo de Assista', width: 28, height: 28 }),
            h('span', null, 'Assista')
          ),
          h(
            'nav',
            { className: 'nav', 'aria-label': 'Navegación principal' },
            h('a', { href: '#demo' }, 'Demo'),
            h('a', { href: '#flujo' }, 'Cómo funciona'),
            h('a', { href: '#faq' }, 'Preguntas')
          )
        )
      )
    ),

    h(
      'main',
      null,

      // Hero limpio y persuasivo estilo Google AI Studio
      h(
        'section',
        { className: 'hero container' },
        h(
          'div',
          { className: 'eyebrow' },
          h('span', { className: 'dot', 'aria-hidden': true }),
          'IA de voz bilingüe (ES / EN) · Disponible 24/7'
        ),
        h(
          'h1',
          { className: 'hero-title' },
          'Tu teléfono atiende y registra ',
          h('span', { className: 'accent' }, 'pedidos solo.')
        ),
        h(
          'p',
          { className: 'hero-copy' },
          'Mientras tu equipo atiende la cocina y el mostrador, Assista contesta cada llamada, ofrece tu menú en Pesos MXN y envía el pedido al panel al instante.'
        ),
        h(
          'div',
          { className: 'hero-actions' },
          h(
            'a',
            { className: 'btn btn-secondary', href: '#flujo' },
            h('span', null, 'Cómo funciona'),
            h(IconArrowRight)
          )
        )
      ),

      // Escenario interactivo estilo Google AI Studio (con Video integrado)
      h(
        'section',
        { id: 'demo', className: 'container showcase-wrap' },
        h(
          'div',
          { className: 'showcase-stage' },

          // Pestañas tipo píldora centradas
          h(
            'div',
            { className: 'pill-tabs', role: 'tablist', 'aria-label': 'Vistas de demostración' },
            ...showcaseTabs.map((tab, idx) =>
              h(
                'button',
                {
                  key: tab.id,
                  type: 'button',
                  role: 'tab',
                  id: `tab-${tab.id}`,
                  className: `pill-tab${idx === 0 ? ' is-active' : ''}`,
                  'aria-selected': idx === 0 ? 'true' : 'false',
                  'aria-controls': `panel-${tab.id}`,
                  'data-tab': tab.id,
                  'data-caption': tab.caption
                },
                tab.label
              )
            )
          ),

          // Subtítulo corto dinámico (igual que Google AI Studio)
          h('p', { id: 'showcase-caption', className: 'showcase-caption' }, showcaseTabs[0].caption),

          // Ventana de producto / reproductor
          h(
            'div',
            { className: 'studio-frame' },

            // Barra superior minimalista de la ventana
            h(
              'div',
              { className: 'studio-chrome' },
              h(
                'div',
                { className: 'chrome-dots', 'aria-hidden': true },
                h('i', null),
                h('i', null),
                h('i', null)
              ),
              h('span', { className: 'chrome-title' }, 'Assista'),
              h('span', { className: 'chrome-pill' }, 'ES / EN · MXN')
            ),

            // PANEL 1: Video principal en reproducción automática continua, sin audio ni controles
            h(
              'div',
              {
                id: 'panel-video',
                role: 'tabpanel',
                'aria-labelledby': 'tab-video',
                className: 'studio-panel is-active'
              },
              h(
                'div',
                { className: 'video-shell' },
                h('video', {
                  id: 'demo-video',
                  className: 'demo-video',
                  src: '/Video_Para_Lnding-Page.mp4',
                  autoPlay: true,
                  loop: true,
                  muted: true,
                  playsInline: true,
                  preload: 'auto',
                  disablePictureInPicture: true,
                  disableRemotePlayback: true,
                  controlsList: 'nodownload noplaybackrate noremoteplayback nofullscreen',
                  tabIndex: -1
                })
              )
            ),

            // PANEL 2: Simulación visual estilo Google AI Studio (Llamada IA)
            h(
              'div',
              {
                id: 'panel-voz',
                role: 'tabpanel',
                'aria-labelledby': 'tab-voz',
                className: 'studio-panel',
                hidden: true
              },
              h(
                'div',
                { className: 'studio-mock' },
                h(
                  'aside',
                  { className: 'mock-sidebar' },
                  h('span', { className: 'mock-kicker' }, 'ASSISTA STUDIO'),
                  h('div', { className: 'mock-nav-item is-active' }, 'Llamada en vivo'),
                  h('div', { className: 'mock-nav-item' }, 'Catálogo MXN'),
                  h('div', { className: 'mock-nav-item' }, 'Historial de voz')
                ),
                h(
                  'div',
                  { className: 'mock-main' },
                  h('span', { className: 'mock-label' }, 'Cliente telefónico'),
                  h('p', { className: 'mock-quote' }, '“Hola, ¿me apartas dos hot dogs y una hamburguesa clásica?”'),
                  h('span', { className: 'mock-label' }, 'Respuesta de Assista IA'),
                  h(
                    'div',
                    { className: 'mock-audio-card' },
                    h('span', { className: 'mock-play-dot', 'aria-hidden': true }, h(IconPlay)),
                    h('div', { className: 'mock-wave', 'aria-hidden': true }, ...waveBars),
                    h('span', { className: 'mock-time' }, '~1.8 s')
                  ),
                  h(
                    'p',
                    { className: 'mock-reply' },
                    '“Claro que sí, son dos hot dogs y una hamburguesa clásica. Tu total es de 245 pesos. ¿A nombre de quién registramos tu pedido?”'
                  )
                ),
                h(
                  'aside',
                  { className: 'mock-settings' },
                  h('span', { className: 'mock-kicker' }, 'CONFIGURACIÓN'),
                  h(
                    'div',
                    { className: 'setting-box' },
                    h('strong', null, 'Voz Bilingüe'),
                    h('span', null, 'Español / Inglés automático')
                  ),
                  h(
                    'div',
                    { className: 'setting-box' },
                    h('strong', null, 'Moneda'),
                    h('span', null, 'Pesos Mexicanos (MXN)')
                  ),
                  h(
                    'div',
                    { className: 'setting-box' },
                    h('strong', null, 'Interrupción activa'),
                    h('span', null, 'Escucha al instante')
                  )
                )
              )
            ),

            // PANEL 3: Captura del panel en vivo
            h(
              'div',
              {
                id: 'panel-panel',
                role: 'tabpanel',
                'aria-labelledby': 'tab-panel',
                className: 'studio-panel',
                hidden: true
              },
              h(
                'div',
                { className: 'panel-preview' },
                h('img', {
                  src: '/demostracion.jpeg',
                  alt: 'Panel de Assista mostrando pedidos pendientes, tomados y terminados en tiempo real',
                  loading: 'lazy'
                })
              )
            ),

            // PANEL 4: Móvil, Tablet y Caja
            h(
              'div',
              {
                id: 'panel-gestion',
                role: 'tabpanel',
                'aria-labelledby': 'tab-gestion',
                className: 'studio-panel',
                hidden: true
              },
              h(
                'div',
                { className: 'mini-features' },
                h(
                  'article',
                  { className: 'mini-card' },
                  h('span', { className: 'mini-tag' }, 'MULTIDISPOSITIVO'),
                  h('h3', null, 'PC, tablet y celular'),
                  h('p', null, 'Interfaz adaptada para barra y cocina con botones táctiles y alertas sonoras al recibir cada orden.')
                ),
                h(
                  'article',
                  { className: 'mini-card' },
                  h('span', { className: 'mini-tag' }, 'CONTROL FINANCIERO'),
                  h('h3', null, 'Corte de caja e historial'),
                  h('p', null, 'Consulta ventas por fecha, desglose entre restaurante y domicilio, y realiza tu arqueo al cierre del turno.')
                ),
                h(
                  'article',
                  { className: 'mini-card' },
                  h('span', { className: 'mini-tag' }, 'ADMINISTRACIÓN'),
                  h('h3', null, 'Catálogo y roles'),
                  h('p', null, 'Actualiza precios en segundos y separa accesos de Administrador y Colaborador con verificación por correo.')
                )
              )
            )
          )
        )
      ),

      // Franja breve de métricas clave (aireada, sin ruido)
      h(
        'section',
        { className: 'container metrics', 'aria-label': 'Beneficios clave' },
        h(
          'div',
          { className: 'metric' },
          h('strong', null, '~1.8 s'),
          h('span', null, 'Respuesta natural por voz')
        ),
        h(
          'div',
          { className: 'metric' },
          h('strong', null, 'ES / EN'),
          h('span', null, 'Atención bilingüe en MXN')
        ),
        h(
          'div',
          { className: 'metric' },
          h('strong', null, '24/7'),
          h('span', null, 'Sin llamadas perdidas en hora pico')
        )
      ),

      // Cómo funciona (4 pasos limpios)
      h(
        'section',
        { id: 'flujo', className: 'container section' },
        h(
          'div',
          { className: 'section-head' },
          h('span', { className: 'section-kicker' }, 'CÓMO FUNCIONA'),
          h('h2', null, 'De la llamada al mostrador en cuatro pasos.')
        ),
        h(
          'div',
          { className: 'steps-grid' },
          ...steps.map(([num, title, desc]) =>
            h(
              'article',
              { key: num, className: 'step-card' },
              h('span', { className: 'step-num' }, num),
              h('h3', null, title),
              h('p', null, desc)
            )
          )
        )
      ),

      // Preguntas frecuentes minimalistas
      h(
        'section',
        { id: 'faq', className: 'container section faq-section' },
        h(
          'div',
          { className: 'section-head' },
          h('span', { className: 'section-kicker' }, 'PREGUNTAS FRECUENTES'),
          h('h2', null, 'Resolvemos tus dudas.')
        ),
        h(
          'div',
          { className: 'faq-list' },
          ...faq.map(([question, answer]) =>
            h(
              'details',
              { key: question, className: 'faq-item' },
              h('summary', null, question),
              h('p', null, answer)
            )
          )
        )
      ),

      // Cierre persuasivo limpio
      h(
        'section',
        { className: 'container section' },
        h(
          'div',
          { className: 'closing-card' },
          h('h2', null, 'Convierte cada llamada en un pedido confirmado.'),
          h(
            'p',
            null,
            'Libera a tu equipo del teléfono sin perder cercanía con tus clientes.'
          ),
          h(
            'a',
            { className: 'btn btn-primary', href: '#demo', 'data-play-demo': 'true' },
            h(IconPlay),
            h('span', null, 'Ver video demostración')
          )
        )
      )
    ),

    // Pie de página minimalista
    h(
      'footer',
      { className: 'footer' },
      h(
        'div',
        { className: 'container footer-inner' },
        h(
          'span',
          { className: 'footer-brand' },
          h('img', { src: '/Logo-Assista.png', alt: '', width: 20, height: 20 }),
          'Assista · Pedidos por voz con IA'
        ),
        h('span', { className: 'footer-meta' }, 'Español / Inglés · Pesos MXN · PC, Tablet y Celular')
      )
    )
  );
}
