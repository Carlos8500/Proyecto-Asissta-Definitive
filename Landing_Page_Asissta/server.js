import express from 'express';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { Landing, faq } from './landing.js';

const app = express();
const port = process.env.PORT || 3000;
const origin = new URL(process.env.SITE_URL || `http://localhost:${port}`).origin;
const css = readFileSync(new URL('./style.css', import.meta.url), 'utf8');

app.disable('x-powered-by');
app.use((req, res, next) => {
  res.set('X-Content-Type-Options', 'nosniff');
  res.set('X-Frame-Options', 'DENY');
  res.set('Referrer-Policy', 'strict-origin-when-cross-origin');
  res.set('Permissions-Policy', 'camera=(), microphone=(), geolocation=()');
  res.set(
    'Content-Security-Policy',
    "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; media-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'"
  );
  next();
});

app.use(express.static(fileURLToPath(new URL('./public/', import.meta.url))));

app.get('/robots.txt', (req, res) =>
  res.type('text').send(`User-agent: *\nAllow: /\nSitemap: ${origin}/sitemap.xml`)
);

app.get('/sitemap.xml', (req, res) =>
  res
    .type('xml')
    .send(
      `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>${origin}/</loc></url></urlset>`
    )
);

app.get('/index.html', (req, res) => res.redirect(301, '/'));

const schema = {
  '@context': 'https://schema.org',
  '@type': 'FAQPage',
  mainEntity: faq.map(([name, text]) => ({
    '@type': 'Question',
    name,
    acceptedAnswer: { '@type': 'Answer', text }
  }))
};

app.get('/', (req, res) => {
  res.send(`<!doctype html>
<html lang="es-MX">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Assista | Asistente de voz con IA para pedidos telefónicos</title>
  <meta name="description" content="Assista contesta llamadas en español e inglés, ofrece tu catálogo en pesos mexicanos (MXN) y registra cada pedido al instante en PC, tablet o celular.">
  <link rel="canonical" href="${origin}/">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>${css}</style>
  <script type="application/ld+json">${JSON.stringify(schema)}</script>
  <script defer src="/app.js"></script>
</head>
<body>${renderToStaticMarkup(React.createElement(Landing))}</body>
</html>`);
});

app.use((req, res) =>
  res
    .status(404)
    .type('html')
    .send(
      '<html lang="es"><body style="font-family:Inter,sans-serif;background:#090b10;color:#f8fafc;display:grid;place-items:center;min-height:100vh;margin:0;text-align:center;"><div><h1>Página no encontrada</h1><a href="/" style="color:#63f5ed;">Volver a Assista</a></div></body></html>'
    )
);

app.listen(port, () => console.log(`Assista Landing Page lista en http://localhost:${port}`));
