"""Trouver le fournisseur d'un produit concurrent.

1. Provenance et délai annoncé : lus par le navigateur du membre (Shopify refuse les robots).
2. Le même produit sur AliExpress : page de recherche publique, puis comparaison des photos (CLIP).
   Les pages produit AliExpress sont protégées par un CAPTCHA : on ne les ouvre pas, on donne le lien.
"""
import asyncio, re, time
from urllib.parse import urlparse, quote
import httpx, numpy as np
import moteur, torch
from transformers import AutoModel, AutoImageProcessor

# DINOv2 (Meta, licence Apache 2.0) : fait pour retrouver le MÊME objet sur deux photos (CLIP reconnaît surtout la catégorie).
DINO, DPROC = None, None
def empreintes_dino(images):
    global DINO, DPROC
    if DINO is None:
        DINO = AutoModel.from_pretrained("facebook/dinov2-small").eval()
        DPROC = AutoImageProcessor.from_pretrained("facebook/dinov2-small")
    out = []
    with torch.no_grad():
        for k in range(0, len(images), 32):
            h = DINO(**DPROC(images=images[k:k + 32], return_tensors="pt")).last_hidden_state
            v = torch.cat([h[:, 0], h[:, 1:].mean(1)], dim=1)   # jeton global + moyenne des morceaux d'image
            out.append((v / v.norm(dim=-1, keepdim=True)).numpy())
    return np.concatenate(out)

ALI = asyncio.Semaphore(2)   # 2 pages AliExpress à la fois au plus (13/12/2026 : les 2 noms d'un même produit en parallèle)
CACHE = {}
REGIONS = {"FR": ("fra", "EUR", "fr_FR"), "BE": ("fra", "EUR", "fr_FR"), "CH": ("fra", "CHF", "fr_FR"), "CA": ("usa", "CAD", "en_US"),
           "US": ("usa", "USD", "en_US"), "GB": ("uk", "GBP", "en_US"), "AU": ("aus", "AUD", "en_US"), "DE": ("deu", "EUR", "de_DE"),
           "ES": ("esp", "EUR", "es_ES"), "IT": ("ita", "EUR", "it_IT"), "NL": ("nld", "EUR", "nl_NL")}

# 1. Provenance et délai annoncé : lus dans le navigateur du membre (public/app/concurrent.js), Shopify refusant les robots.

# ---------- 2. AliExpress ----------
JS_LISTE = """() => {
  const trouve = (o, d = 0) => { if (!o || typeof o !== 'object' || d > 9) return null; if (o.itemList && Array.isArray(o.itemList.content)) return o.itemList.content;
    for (const k in o) { const r = trouve(o[k], d + 1); if (r) return r; } return null; };
  const l = trouve(window._dida_config_ && window._dida_config_._init_data_) || [];
  return l.filter(x => x && x.productId).map(x => ({
    id: x.productId, titre: x.title && x.title.displayTitle, image: x.image && x.image.imgUrl,
    photos: (x.images || []).map(i => i && i.imgUrl).filter(Boolean).slice(0, 4),
    prix: x.prices && x.prices.salePrice && x.prices.salePrice.minPrice, devise: x.prices && x.prices.salePrice && x.prices.salePrice.currencyCode,
    vendus: x.trade && x.trade.realTradeCount, choice: (x.sellingPoints || []).some(s => /choice/i.test(s.source || '')),
    livraison: (x.sellingPoints || []).map(s => ((s.materials || [])[0] || {}).value || '').map(v => v.replace(/<[^>]+>/g, '')).find(v => /livr|deliver|ship|verzend|lever/i.test(v)) || null }));
}"""


async def recherche_ali(q, pays):
    site, dev, loc = REGIONS.get(pays, REGIONS["FR"])
    nav = await moteur.navigateur()
    ctx = await nav.new_context(locale=loc.replace("_", "-"), user_agent=moteur.UA, viewport={"width": 1400, "height": 1600})
    await ctx.add_cookies([{"name": "aep_usuc_f", "value": f"site={site}&c_tp={dev}&region={pays}&b_locale={loc}", "domain": ".aliexpress.com", "path": "/"}])
    try:
        page = await ctx.new_page()
        await page.route(re.compile(r".*\.(png|jpg|jpeg|gif|webp|mp4|woff2?)(\?.*)?$"), lambda r: r.abort())
        slug = re.sub(r"[^a-z0-9]+", "-", moteur.norm(q)).strip("-")
        await page.goto(f"https://www.aliexpress.com/w/wholesale-{slug}.html", wait_until="domcontentloaded", timeout=45000)
        l = []
        for _ in range(14):                       # 13/12/2026 : lit dès que la liste est là (0,3 s) au lieu d'attendre 2,5 s fixes
            await page.wait_for_timeout(300)
            if "punish" in page.url: return None
            l = await page.evaluate(JS_LISTE)
            if l: break
        if not l and "captcha" in (await page.title()).lower(): return None
        return l
    except Exception:
        return None
    finally:
        await ctx.close()


def lien_image(src):
    s = "https:" + src if src and src.startswith("//") else src
    return s + "_220x220.jpg" if s and "alicdn" in s and re.search(r"\.(jpg|jpeg|png|webp)$", s) else s


async def trouver(d):
    """d : {q (mots-clés anglais), titre, image, photos (photos du concurrent, lues par le navigateur du membre), pays}
    La provenance et le délai annoncé sont lus dans le navigateur du membre (Shopify refuse les robots)."""
    q, pays = (d.get("q") or d.get("titre") or "").strip()[:130], (d.get("pays") or "FR").upper()[:2]
    requetes = [x.strip() for x in q.split("|") if x.strip()][:2] or [q]
    # Mots en français (mot cherché par le membre, fiche française) : traduits en anglais pour AliExpress (Opus-MT, gratuit).
    try:
        import noms
        requetes = list(dict.fromkeys(noms.traduire_en(x, "FR") if re.search(r"[àâçéèêëîïôûùüÿœ]|\b(de|du|des|le|la|les|pour|avec|sans)\b", x.lower()) else x for x in requetes))
    except Exception as e:
        print("traduction fournisseur :", type(e).__name__, flush=True)
    refs_src = list(dict.fromkeys([x for x in ([d.get("image")] + list(d.get("photos") or [])) if x]))[:5]
    cle = (q.lower(), pays, tuple(refs_src))
    if cle in CACHE and time.time() - CACHE[cle][0] < 86400: return CACHE[cle][1]
    t0 = time.time()
    # Deux recherches (nom précis, puis nom plus large), l'une après l'autre ; tous les résultats sont comparés.
    async def une(rq):
        async with ALI: return await recherche_ali(rq, pays)
    t_refs = asyncio.ensure_future(asyncio.gather(*(moteur.charger_image(s) for s in refs_src)))   # photos du concurrent pendant la recherche
    # 13/12/2026 : DHgate et Made-in-China cherchés en même temps qu'AliExpress (nom anglais le plus précis).
    import autres_sites
    taches = [une(rq) for rq in requetes] + [autres_sites.recherche(n, requetes[0]) for n in autres_sites.SITES]
    listes = list(await asyncio.gather(*taches))
    for l in listes[:len(requetes)]:
        for x in (l or []): x.setdefault("source", "aliexpress"); x.setdefault("nomSource", "AliExpress")
    bloque = all(l is None for l in listes)
    res_sources = {n: (None if l is None else len(l)) for n, l in zip(["aliexpress"] * len(requetes) + list(autres_sites.SITES), listes)}
    items, vus = [], set()
    # On alterne les sites pour que chacun ait sa place dans le tri rapide (80 produits au plus).
    files = [list(l or []) for l in listes]
    while any(files):
        for f in files:
            if f:
                x = f.pop(0)
                if x["id"] not in vus: vus.add(x["id"]); items.append(x)
    res = {"q": q, "pays": pays, "bloque": bloque, "lus": len(items), "produits": [], "sources": res_sources}
    refs = [x for x in await t_refs if x is not None]
    if items and refs:
        items = items[:100]
        vr = moteur.empreintes(refs)
        # 13/12/2026, en 2 temps : 1) tri rapide sur la photo principale de chaque produit (CLIP seul) ;
        # 2) comparaison fine (3 photos, CLIP + DINOv2) sur les 15 meilleurs seulement.
        p1 = [(i, lien_image(x.get("image") or (x.get("photos") or [None])[0])) for i, x in enumerate(items)]
        im1 = await asyncio.gather(*(moteur.charger_image(u) for _, u in p1 if u))
        ok1 = [(i, im) for (i, u), im in zip([t for t in p1 if t[1]], im1) if im is not None]
        if ok1:
            v1 = np.concatenate([moteur.empreintes([im for _, im in ok1[k:k + 32]]) for k in range(0, len(ok1), 32)])
            s1 = (v1 @ vr.T).max(axis=1)
            garde = {i for (i, _), _s in sorted(zip(ok1, s1), key=lambda z: -z[1])[:18]}
        else:
            garde = set(range(min(15, len(items))))
        srcs = [(i, lien_image(u)) for i, x in enumerate(items) if i in garde for u in (x.get("photos") or [x.get("image")])[:3] if u]
        imgs = await asyncio.gather(*(moteur.charger_image(u) for _, u in srcs))
        ok = [(i, im) for (i, _), im in zip(srcs, imgs) if im is not None]
        if ok:
            vi = np.concatenate([moteur.empreintes([im for _, im in ok[k:k + 32]]) for k in range(0, len(ok), 32)])
            sims = (vi @ vr.T).max(axis=1)
            dims = (empreintes_dino([im for _, im in ok]) @ empreintes_dino(refs).T).max(axis=1)
            best, bestd = {}, {}
            for (i, _), s_, d_ in zip(ok, sims, dims):
                best[i] = max(best.get(i, 0), float(s_)); bestd[i] = max(bestd.get(i, 0), float(d_))
            for i, s_ in best.items():
                x = items[i]
                x["clip"], x["dino"] = round(s_ * 100), round(bestd[i] * 100)
                x["ressemblance"] = round((x["clip"] + x["dino"]) / 2)   # CLIP (même type) + DINOv2 (même objet)
                x["image"] = "https:" + x["image"] if (x.get("image") or "").startswith("//") else x.get("image")
                x["lien"] = x.get("lien") or f"https://www.aliexpress.com/item/{x['id']}.html"
                x.pop("photos", None)
            tri, vues = [], set()
            for x in sorted((items[i] for i in best), key=lambda x: -x["ressemblance"]):
                if x.get("image") in vues: continue        # même photo = même annonce recopiée par plusieurs vendeurs
                vues.add(x.get("image")); tri.append(x)
            res["produits"] = tri[:10]
            res["parClip"] = [x["id"] for x in sorted((items[i] for i in best), key=lambda x: -x["clip"])[:3]]
    res["temps"] = round(time.time() - t0, 1)
    CACHE[cle] = (time.time(), res)
    if len(CACHE) > 500: CACHE.pop(next(iter(CACHE)))
    return res
