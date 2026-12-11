"""Trouver le fournisseur d'un produit concurrent.

1. Provenance (fiche publique de la boutique) : codes article (SKU) et délai annoncé à ses clients.
2. Le même produit sur AliExpress : page de recherche publique, puis comparaison des photos (CLIP).
   Les pages produit AliExpress sont protégées par un CAPTCHA : on ne les ouvre pas, on donne le lien.
"""
import asyncio, re, time
from urllib.parse import urlparse, quote
import httpx, numpy as np
import moteur

ALI = asyncio.Semaphore(1)   # une recherche AliExpress à la fois, pour ne pas surcharger le site
CACHE = {}
REGIONS = {"FR": ("fra", "EUR", "fr_FR"), "BE": ("fra", "EUR", "fr_FR"), "CH": ("fra", "CHF", "fr_FR"), "CA": ("usa", "CAD", "en_US"),
           "US": ("usa", "USD", "en_US"), "GB": ("uk", "GBP", "en_US"), "AU": ("aus", "AUD", "en_US"), "DE": ("deu", "EUR", "de_DE"),
           "ES": ("esp", "EUR", "es_ES"), "IT": ("ita", "EUR", "it_IT"), "NL": ("nld", "EUR", "nl_NL")}

# ---------- 1. Provenance ----------
SKU_ALI = re.compile(r"^\d+:\d+(#[^;]*)?(;\d+:\d+(#[^;]*)?)*$")          # codes de variantes AliExpress (ex. 14:29#black;5:361385#M)
SKU_CJ = re.compile(r"^CJ[A-Z0-9]{6,}", re.I)                            # références CJ Dropshipping (préfixe CJ)
SKU_AGENT = re.compile(r"^([A-Z]{2})(\d{7,9})")                          # 2 lettres + 8 chiffres, suffixe couleur en pinyin
PINYIN = {"HEI": "noir", "BAI": "blanc", "LAN": "bleu", "HONG": "rouge", "HUI": "gris", "LV": "vert", "FEN": "rose", "ZI": "violet",
          "HUANG": "jaune", "KAFEI": "café", "MI": "beige", "JIN": "doré", "YIN": "argent", "CHENG": "orange", "ZONG": "marron"}
DELAI = re.compile(r"[^.!?\n]{0,90}?\b(\d{1,2})\s?(?:à|-|–|to|a)\s?(\d{1,2})\s?(jours ouvrés|jours ouvrables|jours|business days|working days|days)\b[^.!?\n]{0,60}", re.I)


def provenance(skus):
    skus = [s.strip() for s in skus if s and s.strip()]
    if not skus: return {"type": "inconnu", "preuve": "La boutique n'affiche pas de code article."}
    if any(SKU_ALI.match(s) for s in skus):
        return {"type": "aliexpress", "preuve": "Ses codes article sont des codes de variantes AliExpress : produit importé d'AliExpress.", "exemple": skus[0][:60]}
    if any(SKU_CJ.match(s) for s in skus):
        return {"type": "cj", "preuve": "Ses codes article commencent par « CJ » : format des références CJ Dropshipping.", "exemple": skus[0][:60]}
    agent = [s for s in skus if SKU_AGENT.match(s)]
    if agent:
        suf = " ".join(agent)
        couleurs = sorted({f"{k} = {v}" for k, v in PINYIN.items() if re.search(rf"\d{k}", suf.upper())})
        m = SKU_AGENT.match(agent[0])
        return {"type": "agent", "famille": f"{m.group(1)}+{len(m.group(2))}", "exemple": agent[0][:60],
                "preuve": "Codes d'agent de sourcing (2 lettres + numéro" + (f", couleurs en chinois : {', '.join(couleurs[:3])}" if couleurs else "") + ") : il passe par un agent, probablement en Chine."}
    return {"type": "propre", "preuve": "Codes article propres à la boutique : son fournisseur n'est pas visible.", "exemple": skus[0][:60]}


async def fiche_concurrent(url):
    """SKU (fiche /products/x.js) et délai annoncé (texte de la page produit)."""
    u = urlparse(url or "")
    m = re.search(r"/products/([^/?#]+)", u.path)
    if not m: return {}
    base = f"{u.scheme or 'https'}://{u.netloc}"
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": moteur.UA}) as c:
            r = await c.get(f"{base}/products/{m.group(1)}.js")
            p = r.json() if r.status_code == 200 else {}
            h = await c.get(f"{base}/products/{m.group(1)}")
            texte = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)[\s\S]*?</\1>", " ", h.text))) if h.status_code == 200 else ""
        delais = [d.group(0).strip() for d in DELAI.finditer(texte)]
        delai = next((d for d in delais if re.search(r"livr|exp[ée]d|deliver|ship|recev|arriv", d, re.I) and not re.search(r"rembours|refund|retour|return", d, re.I)), None)
        return {"skus": [v.get("sku") for v in (p.get("variants") or [])][:20], "vendeur": p.get("vendor"), "delai": delai[:160] if delai else None,
                "statut": [r.status_code, h.status_code]}
    except Exception as e:
        return {"statut": type(e).__name__}


# ---------- 2. AliExpress ----------
JS_LISTE = """() => {
  const trouve = (o, d = 0) => { if (!o || typeof o !== 'object' || d > 9) return null; if (o.itemList && Array.isArray(o.itemList.content)) return o.itemList.content;
    for (const k in o) { const r = trouve(o[k], d + 1); if (r) return r; } return null; };
  const l = trouve(window._dida_config_ && window._dida_config_._init_data_) || [];
  return l.filter(x => x && x.productId).map(x => ({
    id: x.productId, titre: x.title && x.title.displayTitle, image: x.image && x.image.imgUrl,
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
        await page.wait_for_timeout(2500)
        if "punish" in page.url or "captcha" in (await page.title()).lower(): return None
        return await page.evaluate(JS_LISTE)
    except Exception:
        return None
    finally:
        await ctx.close()


def lien_image(src):
    s = "https:" + src if src and src.startswith("//") else src
    return s + "_220x220.jpg" if s and re.search(r"\.(jpg|jpeg|png|webp)$", s) else s


async def trouver(d):
    """d : {q (mots-clés anglais), titre, image (photo du concurrent), url (fiche du concurrent, facultatif), pays}"""
    q, pays = (d.get("q") or d.get("titre") or "").strip()[:80], (d.get("pays") or "FR").upper()[:2]
    cle = (q.lower(), pays, d.get("image") or "", d.get("url") or "")
    if cle in CACHE and time.time() - CACHE[cle][0] < 86400: return CACHE[cle][1]
    t0 = time.time()
    fiche_t = asyncio.create_task(fiche_concurrent(d.get("url")))
    async with ALI:
        items = await recherche_ali(q, pays)
        await asyncio.sleep(1.5)
    fiche = await fiche_t
    res = {"q": q, "pays": pays, "provenance": provenance(fiche.get("skus") or []) if fiche else None,
           "delaiAnnonce": fiche.get("delai") if fiche else None, "lecture": fiche.get("statut"), "bloque": items is None, "lus": len(items or []), "produits": []}
    ref = await moteur.charger_image(d["image"]) if d.get("image") else None
    if items and ref is not None:
        imgs = await asyncio.gather(*(moteur.charger_image(lien_image(x["image"])) for x in items))
        ok = [(x, im) for x, im in zip(items, imgs) if im is not None]
        if ok:
            sims = moteur.empreintes([im for _, im in ok]) @ moteur.empreintes([ref])[0]
            for (x, _), s in zip(ok, sims):
                x["ressemblance"] = round(float(s) * 100)
                x["image"] = "https:" + x["image"] if (x.get("image") or "").startswith("//") else x.get("image")
                x["lien"] = f"https://www.aliexpress.com/item/{x['id']}.html"
            res["produits"] = sorted((x for x, _ in ok), key=lambda x: -x["ressemblance"])[:8]
    res["temps"] = round(time.time() - t0, 1)
    CACHE[cle] = (time.time(), res)
    if len(CACHE) > 500: CACHE.pop(next(iter(CACHE)))
    return res
