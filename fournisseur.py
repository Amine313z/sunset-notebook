"""Trouver le fournisseur d'un produit concurrent.

1. Provenance et délai annoncé : lus par le navigateur du membre (Shopify refuse les robots).
2. Le même produit sur AliExpress : page de recherche publique, puis comparaison des photos (CLIP).
   Les pages produit AliExpress sont protégées par un CAPTCHA : on ne les ouvre pas, on donne le lien.
"""
import asyncio, base64, io, re, time
from urllib.parse import urlparse, quote
import httpx, numpy as np
import moteur, torch
from PIL import Image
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

# 17/12/2026 : « mean must have 1 elements » (49 recherches perdues) venait d'images que les modèles lisent mal
# (pixel de suivi, image sans 3 couches de couleur, GIF animé, WebP abîmé, bandeau très étiré).
# Chaque image est vérifiée et convertie en RVB ; une image refusée par un modèle est écartée seule, sans faire échouer la recherche.
def image_sure(im):
    try:
        if im is None or getattr(im, "is_animated", False): return None
        im.load()
        w, h = im.size
        if min(w, h) < 32 or max(w, h) / min(w, h) > 12: return None
        if im.mode != "RGB": im = im.convert("RGB")
        a = np.asarray(im)
        if a.ndim != 3 or a.shape[2] != 3: return None
        return im
    except Exception:
        return None


async def charger(src):
    if not src: return None
    try:
        if src.startswith("data:"):
            data = base64.b64decode(src.split(",", 1)[1])
        else:
            r = await moteur.CLIENT.get(src)
            if r.status_code != 200 or len(r.content) < 200: return None
            data = r.content
        return image_sure(Image.open(io.BytesIO(data)))
    except Exception:
        return None


async def charger_premiere(srcs):
    """Première photo lisible de la liste (photo principale, sinon photos secondaires)."""
    for u in srcs:
        im = await charger(u)
        if im is not None: return im
    return None


def empreintes_sures(fn, images):
    """(vecteurs, indices gardés) : par paquets de 32 ; si un paquet échoue, image par image, et l'image fautive est écartée."""
    vecs, garde = [], []
    for k in range(0, len(images), 32):
        paquet = images[k:k + 32]
        try:
            vecs.append(fn(paquet)); garde += range(k, k + len(paquet)); continue
        except Exception as e:
            print("empreintes, paquet refusé :", type(e).__name__, str(e)[:80], flush=True)
        for j, im in enumerate(paquet):
            try:
                vecs.append(fn([im])); garde.append(k + j)
            except Exception:
                pass
    return (np.concatenate(vecs) if vecs else None), garde


ALI = asyncio.Semaphore(2)
ALI_BLOQUE = [0.0]   # 17/12/2026 : au premier blocage (CAPTCHA / « punish »), plus aucune page AliExpress pendant 15 min   # 2 pages AliExpress à la fois au plus (13/12/2026 : les 2 noms d'un même produit en parallèle)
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
    prix: x.prices && x.prices.salePrice && x.prices.salePrice.minPrice,
    prixMax: (x.prices && x.prices.salePrice && (x.prices.salePrice.maxPrice || (() => { const m = String(x.prices.salePrice.formattedPrice || '').match(/[-–~]\\s*[^\\d]{0,4}(\\d+(?:[.,]\\d+)?)/); return m ? parseFloat(m[1].replace(',', '.')) : null; })())) || null,
    prixBarre: x.prices && x.prices.originalPrice && x.prices.originalPrice.minPrice || null, devise: x.prices && x.prices.salePrice && x.prices.salePrice.currencyCode,
    vendus: x.trade && x.trade.realTradeCount, choice: (x.sellingPoints || []).some(s => /choice/i.test(s.source || '')),
    livraison: (x.sellingPoints || []).map(s => ((s.materials || [])[0] || {}).value || '').map(v => v.replace(/<[^>]+>/g, '')).find(v => /livr|deliver|ship|verzend|lever/i.test(v)) || null }));
}"""


async def recherche_ali(q, pays):
    # 17/12/2026 : titres toujours en anglais (site global), quel que soit le pays ; seuls la devise et le pays de livraison changent.
    # Avant, NL/DE/IT rendaient des titres néerlandais, allemands, italiens que le serveur ne comprenait pas.
    site, dev, loc = REGIONS.get(pays, REGIONS["FR"])
    site, loc = ("usa", "en_US") if pays == "US" else ("glo", "en_US")
    pays = pays if pays in REGIONS else "FR"
    nav = await moteur.navigateur()
    ctx = await nav.new_context(locale="en-US", user_agent=moteur.UA, viewport={"width": 1400, "height": 1600})
    await ctx.add_cookies([{"name": "aep_usuc_f", "value": f"site={site}&c_tp={dev}&region={pays}&b_locale={loc}", "domain": ".aliexpress.com", "path": "/"}])
    try:
        page = await ctx.new_page()
        await page.route(re.compile(r".*\.(png|jpg|jpeg|gif|webp|mp4|woff2?)(\?.*)?$"), lambda r: r.abort())
        slug = re.sub(r"[^a-z0-9]+", "-", moteur.norm(q)).strip("-")
        await page.goto(f"https://www.aliexpress.com/w/wholesale-{slug}.html", wait_until="domcontentloaded", timeout=45000)
        l = []
        for _ in range(14):                       # 13/12/2026 : lit dès que la liste est là (0,3 s) au lieu d'attendre 2,5 s fixes
            await page.wait_for_timeout(300)
            if "punish" in page.url: ALI_BLOQUE[0] = time.time() + 900; return None
            l = await page.evaluate(JS_LISTE)
            if l: break
        if not l and "captcha" in (await page.title()).lower(): ALI_BLOQUE[0] = time.time() + 900; return None
        return l
    except Exception:
        return None
    finally:
        await ctx.close()


def lien_image(src):
    s = "https:" + src if src and src.startswith("//") else src
    return s + "_220x220.jpg" if s and "alicdn" in s and re.search(r"\.(jpg|jpeg|png|webp)$", s) else s


# ---------- Mots cherchés (17/12/2026) ----------
PROMO = re.compile(r"\d+\s?%|\b(?:off|sale|promo|soldes?|final hours|last chance|limited|bundle|buy \d+|get \d+|free shipping|livraison offerte|gratuit[es]?|pack de \d+|lot de \d+|\d+\s?(?:pcs|pieces?|pièces?))\b", re.I)
LANGUES = [  # repérage simple de la langue d'un nom, pour la traduction de secours (Opus-MT)
    ("FR", re.compile(r"[àâçéèêëîïôûùœ]|\b(de|du|des|le|la|les|pour|avec|sans|et)\b")),
    ("DE", re.compile(r"[äöüß]|\b(der|die|das|und|für|mit|ohne|für)\b")),
    ("NL", re.compile(r"\b(het|een|voor|met|zonder|en|van)\b|ij")),
    ("IT", re.compile(r"\b(per|con|senza|della|delle|di|il|gli)\b")),
    ("ES", re.compile(r"[ñ¿¡]|\b(para|con|sin|del|el|los|las|y)\b")),
]
ANGLAIS = re.compile(r"\b(for|with|and|the|of|set|kit|portable|electric|holder|cover|car|dog|cat|baby|mini|pro)\b")


def en_anglais(t):
    """Nom en anglais quelle que soit la langue (Google détecte la langue ; Opus-MT en secours)."""
    t = (t or "").strip()
    if not t: return t
    bas = t.lower()
    langue = next((c for c, rx in LANGUES if rx.search(bas)), None)
    if langue is None or (ANGLAIS.search(bas) and not re.search(r"[^\x00-\x7f]", bas)): return t
    try:
        import noms
        try:
            g = noms.traduire_google(t, "auto")
            if g: return g
        except Exception as e:
            print("traduction google :", type(e).__name__, flush=True)
        return noms.traduire_opus(t, langue)
    except Exception as e:
        print("traduction fournisseur :", type(e).__name__, flush=True)
        return t


def marque_de(d):
    """Mots de la marque : nom de domaine de la boutique (vaculy.com → vaculy)."""
    try:
        h = urlparse(d.get("url") or d.get("lien") or "").netloc.lower().removeprefix("www.")
        base = re.sub(r"\.(myshopify\.com|com|co|net|shop|store|fr|de|nl|it|es|be|ch|ca|au|uk|io)(\.[a-z]{2})?$", "", h)
        return {m for m in re.split(r"[^a-z0-9]+", moteur.norm(base)) if len(m) >= 4}
    except Exception:
        return set()


def nettoyer(t, marque):
    t = PROMO.sub(" ", t or "")
    mots = [m for m in re.split(r"[\s|/,;:()\[\]+]+", t) if m]
    def de_marque(m):
        n = moteur.norm(m)
        return len(n) >= 4 and any(n == b or b in n or (n in b and len(n) >= 0.7 * len(b)) for b in marque)
    mots = [m for m in mots if not de_marque(m)]
    mots = [m for m in mots if not re.fullmatch(r"[\W\d_]+", m) and not re.fullmatch(r"[a-z]+\d{2,}|\d+[a-z]{0,2}", m.lower())]
    return " ".join(mots[:9]).strip()


def construire_requetes(d):
    """Jusqu'à 3 noms anglais : ceux reçus (q, séparés par |), puis, si q est court ou contient une marque ou une promo,
    un nom tiré du titre nettoyé. Doublons retirés."""
    q = (d.get("q") or d.get("titre") or "").strip()[:130]
    marque = marque_de(d)
    recus = [x.strip() for x in q.split("|") if x.strip()][:2] or ([q] if q else [])
    propres = [nettoyer(x, marque) for x in recus]          # sans marque, promo ni reste de référence (« earphones1511 »)
    court = not any(propres) or any(len(x.split()) <= 2 for x in propres)
    sale = any(len(c.split()) < len(x.split()) for x, c in zip(recus, propres))
    requetes = [en_anglais(c) for c in propres if c]
    if (court or sale) and d.get("titre"):
        t = nettoyer(d["titre"], marque)
        if len(t.split()) >= 2: requetes.append(en_anglais(t))
    vus, out = set(), []
    for r in requetes:
        k = " ".join(sorted(set(moteur.norm(r).split())))
        if r and k not in vus: vus.add(k); out.append(r[:120])
    return out[:3] or ([q] if q else [])


def marquer_prix(x):
    """Prix d'appel (≤ 1,5) : le candidat est gardé avec son prix max et marqué « prix à vérifier » (le serveur trie les faux)."""
    try:
        p = float(x.get("prix") or 0)
    except (TypeError, ValueError):
        p = 0
    if 0 < p <= 1.5:
        x["prixAppel"] = True
        x["prixAVerifier"] = True
        x["etatPrix"] = "prix à vérifier"


async def trouver(d):
    """d : {q (mots-clés anglais), titre, url, image, photos (photos du concurrent, lues par le navigateur du membre), pays}
    La provenance et le délai annoncé sont lus dans le navigateur du membre (Shopify refuse les robots)."""
    q, pays = (d.get("q") or d.get("titre") or "").strip()[:130], (d.get("pays") or "FR").upper()[:2]
    try:
        requetes = construire_requetes(d)
    except Exception as e:
        print("requêtes fournisseur :", type(e).__name__, flush=True)
        requetes = [x.strip() for x in q.split("|") if x.strip()][:2] or [q]
    refs_src = list(dict.fromkeys([x for x in ([d.get("image")] + list(d.get("photos") or [])) if x]))[:5]
    cle = (q.lower(), (d.get("titre") or "").lower()[:80], pays, tuple(refs_src))
    if cle in CACHE and time.time() - CACHE[cle][0] < 86400: return CACHE[cle][1]
    t0 = time.time()
    # Les recherches AliExpress (2 au plus en même temps), DHgate et Made-in-China en même temps ; tous les résultats sont comparés.
    async def une(rq):
        async with ALI:
            if time.time() < ALI_BLOQUE[0]: return None
            return await recherche_ali(rq, pays)
    t_refs = asyncio.ensure_future(asyncio.gather(*(charger(s) for s in refs_src)))   # photos du concurrent pendant la recherche
    import autres_sites
    taches = [une(rq) for rq in requetes] + [autres_sites.recherche(n, requetes[0]) for n in autres_sites.SITES]
    listes = list(await asyncio.gather(*taches))
    for l in listes[:len(requetes)]:
        for x in (l or []): x.setdefault("source", "aliexpress"); x.setdefault("nomSource", "AliExpress")
    bloque = all(l is None for l in listes)
    ali = [l for l in listes[:len(requetes)] if l is not None]
    res_sources = {"aliexpress": sum(len(l) for l in ali) if ali else None}
    res_sources.update({n: (None if l is None else len(l)) for n, l in zip(autres_sites.SITES, listes[len(requetes):])})
    items, vus = [], set()
    # On alterne les sites pour que chacun ait sa place dans le tri rapide ; candidats fusionnés et dédoublonnés.
    files = [list(l or []) for l in listes]
    while any(files):
        for f in files:
            if f:
                x = f.pop(0)
                if x.get("id") and x["id"] not in vus: vus.add(x["id"]); items.append(x)
    for x in items: marquer_prix(x)
    res = {"q": q, "requetes": requetes, "pays": pays, "bloque": bloque, "lus": len(items), "produits": [], "sources": res_sources}
    refs = [x for x in await t_refs if x is not None]
    if items and not refs: res["photoIllisible"] = True
    if items and refs:
        try:
            await comparer(items[:100], refs, res)
        except Exception as e:     # résultat partiel plutôt qu'une erreur : la liste lue est rendue sans ressemblance
            print("comparaison fournisseur :", type(e).__name__, str(e)[:120], flush=True)
            res["partiel"] = True
            res["produits"] = [nettoyer_sortie(x) for x in items[:10]]
    res["temps"] = round(time.time() - t0, 1)
    CACHE[cle] = (time.time(), res)
    if len(CACHE) > 500: CACHE.pop(next(iter(CACHE)))
    return res


def nettoyer_sortie(x):
    x["image"] = "https:" + x["image"] if (x.get("image") or "").startswith("//") else x.get("image")
    x["lien"] = x.get("lien") or f"https://www.aliexpress.com/item/{x['id']}.html"
    x.pop("photos", None); x.pop("_im", None)
    return x


async def comparer(items, refs, res):
    """13/12/2026, en 2 temps : 1) tri rapide sur une photo de chaque produit (CLIP seul) ;
    2) comparaison fine (3 photos, CLIP + DINOv2) sur les 18 meilleurs seulement.
    17/12/2026 : photo principale illisible → photos secondaires ; image refusée par un modèle → écartée seule."""
    vr, ok_r = empreintes_sures(moteur.empreintes, refs)
    if vr is None: res["photoIllisible"] = True; return
    refs = [refs[k] for k in ok_r]
    srcs1 = [[lien_image(u) for u in ([x.get("image")] + list(x.get("photos") or [])) if u][:3] for x in items]
    im1 = await asyncio.gather(*(charger_premiere(l) for l in srcs1))
    ok1 = [(i, im) for i, im in enumerate(im1) if im is not None]
    garde = set()
    if ok1:
        v1, k1 = empreintes_sures(moteur.empreintes, [im for _, im in ok1])
        if v1 is not None:
            s1 = (v1 @ vr.T).max(axis=1)
            garde = {ok1[k][0] for k, _s in sorted(zip(k1, s1), key=lambda z: -z[1])[:18]}
    if not garde:
        garde = set(range(min(15, len(items))))
    srcs = [(i, lien_image(u)) for i, x in enumerate(items) if i in garde for u in list(dict.fromkeys((x.get("photos") or []) + [x.get("image")]))[:3] if u]
    imgs = await asyncio.gather(*(charger(u) for _, u in srcs))
    ok = [(i, im) for (i, _), im in zip(srcs, imgs) if im is not None]
    if not ok: return
    vi, ki = empreintes_sures(moteur.empreintes, [im for _, im in ok])
    if vi is None: return
    sims = dict(zip(ki, (vi @ vr.T).max(axis=1)))
    dims = {}
    vd_r, _ = empreintes_sures(empreintes_dino, refs)
    if vd_r is not None:
        vd, kd = empreintes_sures(empreintes_dino, [im for _, im in ok])
        if vd is not None: dims = dict(zip(kd, (vd @ vd_r.T).max(axis=1)))
    best, bestd = {}, {}
    for k, (i, _) in enumerate(ok):
        if k not in sims: continue
        best[i] = max(best.get(i, 0), float(sims[k]))
        if k in dims: bestd[i] = max(bestd.get(i, 0), float(dims[k]))
    for i, s_ in best.items():
        x = items[i]
        x["clip"] = round(s_ * 100)
        x["dino"] = round(bestd[i] * 100) if i in bestd else x["clip"]
        x["ressemblance"] = round((x["clip"] + x["dino"]) / 2)   # CLIP (même type) + DINOv2 (même objet)
        nettoyer_sortie(x)
    tri, vues = [], set()
    for x in sorted((items[i] for i in best), key=lambda x: -x["ressemblance"]):
        if x.get("image") in vues: continue        # même photo = même annonce recopiée par plusieurs vendeurs
        vues.add(x.get("image")); tri.append(x)
    res["produits"] = tri[:10]
    res["parClip"] = [x["id"] for x in sorted((items[i] for i in best), key=lambda x: -x["clip"])[:3]]
