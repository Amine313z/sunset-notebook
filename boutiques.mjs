// Lecteur des grandes boutiques (02/01/2027) : pays, nombre de produits, prix et meilleur produit de chaque boutique de la base.
// Meme lenteur que catalogues.mjs : 2,5 s entre deux lectures, une seule a la fois. Au "429" : arret du passage, rien n'est contourne.
// Si catalogues.mjs tourne, ce lecteur s'arrete : jamais deux lecteurs en meme temps.
const SERVEUR = (process.env.SERVEUR_URL || '').replace(/\/$/, '');
const CLE = process.env.SERVEUR_CLE;
if (!CLE || !SERVEUR) { console.log('SERVEUR_URL / SERVEUR_CLE manquants'); process.exit(1); }
const N = 30, ECART = Number(process.env.ECART || 2500);
const UA = 'Mozilla/5.0 (compatible; CatalogReader/1.0)';
const pause = (ms) => new Promise((r) => setTimeout(r, ms));
const admin = (chemin, init = {}) => fetch(SERVEUR + chemin, { ...init, headers: { 'x-admin-cle': CLE, 'content-type': 'application/json', ...(init.headers || {}) } });

async function lire(url) {
  try {
    const r = await fetch(url, { headers: { 'user-agent': UA, accept: 'application/json' }, redirect: 'follow', signal: AbortSignal.timeout(15000) });
    const t = await r.text();
    let data = null; try { data = JSON.parse(t); } catch { /* pas du JSON */ }
    return { status: r.status, data };
  } catch (e) { return { status: 0, erreur: String(e.message || e).slice(0, 60) }; }
}
// Seulement ce dont le serveur a besoin (niche, prix, image, dates), pour un envoi léger.
const leger = (p) => {
  const prix = (p.variants || []).map((v) => Number(v.price)).filter((n) => !isNaN(n));
  const barre = (p.variants || []).map((v) => Number(v.compare_at_price)).filter((n) => n > 0);
  return { title: p.title, product_type: p.product_type, tags: p.tags, handle: p.handle, published_at: p.published_at || p.created_at,
    price: prix.length ? Math.min(...prix) : null, compare: barre.length ? Math.max(...barre) : null,
    image: p.images?.[0]?.src || null, nimages: (p.images || []).length, bodylen: String(p.body_html || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().length };
};

// 18/12/2026 : page « meilleures ventes » de la boutique (1 page) : les 20 premiers produits, dans l'ordre des ventes.
// 5 refus (403) de suite sur cette page : Shopify n'en veut plus, on s'arrête comme pour un « 429 ».
let refus = 0;
async function lireVentes(origine) {
  try {
    const r = await fetch(`${origine}/collections/all?sort_by=best-selling`, { headers: { 'user-agent': UA, accept: 'text/html' }, redirect: 'follow', signal: AbortSignal.timeout(15000) });
    const h = await r.text(); refus = r.status === 403 ? refus + 1 : 0;
    if (!r.ok) return { status: refus >= 5 ? 429 : r.status, handles: [] };
    const m = h.search(/main-collection|product-grid|collection-grid|ProductGrid|CollectionProductGrid|collection-products|product-list/), handles = [];
    for (const x of h.slice(Math.max(0, m)).matchAll(/href="[^"]*?\/products\/([^"?#/]+)/g)) {
      let hd = x[1]; try { hd = decodeURIComponent(hd); } catch { /* gardé tel quel */ }
      if (!handles.includes(hd)) handles.push(hd); if (handles.length >= 20) break;
    }
    const langue = (h.match(/<html[^>]*\slang="([a-zA-Z-]+)"/) || [])[1];
    return { status: r.status, handles, langue: langue ? langue.slice(0, 2).toLowerCase() : null };
  } catch { return { status: 0, handles: [] }; }
}


const PAYS = new Set('FR BE CH LU DE AT ES IT NL IE UK GB US CA AU NZ SE DK PL SG HK JP KR PH MY AE'.split(' '));
async function autreEnCours() {
  if (!process.env.GH_TOKEN) return false;
  for (const etat of ['in_progress', 'queued']) {
    try { const r = await fetch(`https://api.github.com/repos/${process.env.GITHUB_REPOSITORY}/actions/workflows/catalogues.yml/runs?status=${etat}&per_page=1`, { headers: { authorization: `Bearer ${process.env.GH_TOKEN}`, accept: 'application/vnd.github+json' } }); if (r.ok && (await r.json()).total_count > 0) return true; } catch { /* on continue */ }
  }
  return false;
}
const DEBUT = Date.now(), DUREE = Number(process.env.DUREE_MIN || 165) * 60e3;
while (Date.now() - DEBUT < DUREE) {
  if (await autreEnCours()) { console.log('catalogues.mjs travaille : place laissee.'); break; }
  const r = await admin(`/api/admin/boutiques/lot?n=${N}`); if (!r.ok) { console.log('Serveur : lot refuse', r.status); break; }
  const { lot = [] } = await r.json(); if (!lot.length) { console.log('Tout est a jour.'); break; }
  const resultats = []; let freine = false;
  for (const origine of lot) {
    const x = { origine, meta: await lire(`${origine}/meta.json`) }; await pause(ECART);
    if (x.meta.status === 429) { freine = true; break; }
    const m = x.meta.data, pays = String(m?.country || '').toUpperCase();
    if (m?.myshopify_domain && (!pays || PAYS.has(pays))) {
      const p = await lire(`${origine}/products.json?limit=250`); await pause(ECART); if (p.status === 429) { freine = true; break; }
      x.produits = { status: p.status, data: p.data ? { products: (p.data.products || []).map(leger) } : null };
      x.ventes = await lireVentes(origine); await pause(ECART); if (x.ventes.status === 429) { freine = true; resultats.push(x); break; }
    }
    resultats.push(x);
  }
  for (let i = 0; i < resultats.length; i += 10) { const e = await admin('/api/admin/boutiques/resultats', { method: 'POST', body: JSON.stringify({ resultats: resultats.slice(i, i + 10) }) }); console.log('Serveur :', e.status, JSON.stringify((await e.json().catch(() => ({}))).bilan || {})); }
  if (freine) { console.log('429 : on s\'arrete la pour ce passage.'); break; }
}
