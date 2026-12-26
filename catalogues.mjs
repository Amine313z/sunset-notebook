// Lecteur de catalogues (GitHub Actions, toutes les heures) : prend un lot de boutiques en attente chez le serveur,
// lit leur catalogue public Shopify une par une (2,5 s d'écart), renvoie ce qu'il a lu. Au « 429 » (Shopify freine) : pause de 15 puis 30 min, arrêt au 3e.
const SERVEUR = (process.env.SERVEUR_URL || '').replace(/\/$/, '');
const CLE = process.env.SERVEUR_CLE;
if (!CLE || !SERVEUR) { console.log('SERVEUR_URL / SERVEUR_CLE manquants'); process.exit(1); }
const N = Number(process.env.LOT || 60), ECART = 2500;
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

// 10/12/2026 : plusieurs lots par passage (GitHub lance mal les passages programmés sur un dépôt neuf).
// Arrêt : file vide, « 429 » de Shopify, ou 110 min écoulées. 10 s de pause entre deux lots.
const DEBUT = Date.now(), DUREE = Number(process.env.DUREE_MIN || 110) * 60e3;
// 20/12/2026 : au lieu de s'arrêter au 1er « 429 », on attend 15 min puis 30 min et on reprend ;
// au 3e freinage du passage, arrêt comme avant. Même écart de 2,5 s entre deux lectures, aucune lecture en parallèle.
const ATTENTES = [15, 30]; let freinages = 0;
while (Date.now() - DEBUT < DUREE) {
  const r = await admin(`/api/admin/concurrents/lot?n=${N}`);
  if (!r.ok) { console.log('Serveur : lot refusé', r.status); break; }
  const { lot = [], phares = [] } = await r.json();
  console.log(`Lot : ${lot.length} boutiques, ${phares.length} produits phares à trouver`);
  if (!lot.length && !phares.length) break;
  const resultats = []; let freine = false;
  for (const origine of phares) {
    const ventes = await lireVentes(origine);
    if (ventes.status === 429) { freine = true; break; }
    resultats.push({ origine, phareSeul: true, ventes });
    console.log(`${ventes.status} ${origine} ${ventes.handles.length} meilleures ventes`);
    await pause(ECART);
  }
  for (const origine of freine ? [] : lot) {
    const meta = await lire(`${origine}/meta.json`);
    if (meta.status === 429) { freine = true; break; }
    let produits = null, ventes = null;
    // Nombre de produits donné par la boutique : hors de 1 à 199 (26/12/2026, avant 10 à 199), inutile d'ouvrir son catalogue (une lecture de moins).
    const nb = Number(meta.data?.published_products_count) || 0, horsTaille = meta.status === 200 && !!meta.data?.myshopify_domain && nb > 0 && nb > 200;
    if (meta.status === 200 && meta.data?.myshopify_domain && !horsTaille) {
      await pause(ECART);
      produits = await lire(`${origine}/products.json?limit=250${/^[A-Z]{3}$/.test(meta.data.currency || '') ? '&currency=' + meta.data.currency : ''}`);
      if (produits.status === 429) { freine = true; break; }
      if (produits.data?.products) produits.data = { products: produits.data.products.map(leger) };
      if (produits.data?.products?.length >= 1 && produits.data.products.length < 200) {
        await pause(ECART); ventes = await lireVentes(origine);
        if (ventes.status === 429) { freine = true; ventes = null; }
      }
    }
    if (meta.data && !meta.data.myshopify_domain && meta.status === 200) meta.data = null;
    else if (meta.data) meta.data = { myshopify_domain: meta.data.myshopify_domain, country: meta.data.country, published_products_count: meta.data.published_products_count, name: meta.data.name, currency: meta.data.currency };
    resultats.push({ origine, meta, produits, ventes, horsTaille });
    console.log(`${meta.status} ${origine} ${produits ? (produits.data?.products?.length ?? produits.status) + ' produits' : horsTaille ? `hors taille (${nb})` : ''}`);
    if (freine) break;
    await pause(ECART);
  }
  if (freine) console.log('429 : Shopify freine.');
  for (let i = 0; i < resultats.length; i += 15) {
    const e = await admin('/api/admin/concurrents/resultats', { method: 'POST', body: JSON.stringify({ resultats: resultats.slice(i, i + 15) }) });
    const j = await e.json().catch(() => ({}));
    console.log('Serveur :', e.status, JSON.stringify(j.bilan || j).slice(0, 400));
  }
  if (freine) {
    const min = ATTENTES[freinages++];
    if (!min || Date.now() - DEBUT + min * 60e3 > DUREE) break;
    console.log(`Pause de ${min} min, puis reprise.`); await pause(min * 60e3); continue;
  }
  await pause(10e3); // 18/12/2026 : 10 s au lieu de 60 ; l'écart de 2,5 s entre deux lectures ne change pas
}
