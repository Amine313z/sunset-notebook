"""Lecture de la bibliothèque publique de pubs et ressemblance de photos (CLIP).
Méthode de lecture inspirée de github.com/RamsesAguirre777/facebook-ads-library-mcp (MIT).
"""
import asyncio, base64, io, json, re, time
from urllib.parse import quote, urlparse

import httpx, numpy as np, torch
from PIL import Image
from playwright.async_api import async_playwright
from transformers import CLIPModel, CLIPProcessor

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
ETAT = {"nav": None, "pw": None}
VERROU = asyncio.Semaphore(3)            # 3 analyses en même temps au plus
CACHE = {}                               # (q, pays, image) -> (heure, résultat), 24 h
MODELE = CLIPModel.from_pretrained("openai/clip-vit-base-patch32").eval()
PROC = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")


async def demarrer():
    ETAT["pw"] = await async_playwright().start()
    ETAT["nav"] = await ETAT["pw"].chromium.launch(headless=True, args=["--no-sandbox"])


async def navigateur():
    if not (ETAT["nav"] and ETAT["nav"].is_connected()):
        ETAT["nav"] = await ETAT["pw"].chromium.launch(headless=True, args=["--no-sandbox"])
    return ETAT["nav"]


def extraire(texte, vers):
    """Lit chaque tableau "collated_results":[...] (données de la page Meta)."""
    i = 0
    while (i := texte.find('"collated_results":[', i)) != -1:
        j, prof, chaine = i + 19, 0, False
        while j < len(texte):
            c = texte[j]
            if chaine:
                if c == "\\": j += 1
                elif c == '"': chaine = False
            elif c == '"': chaine = True
            elif c in "[{": prof += 1
            elif c in "]}":
                prof -= 1
                if prof == 0: break
            j += 1
        try:
            for a in json.loads(texte[i + 19:j + 1]):
                if a and a.get("ad_archive_id"): vers[a["ad_archive_id"]] = a
        except Exception:
            pass
        i = j


def propre(a):
    s = a.get("snapshot") or {}
    carte = (s.get("cards") or [{}])[0] or {}
    img = ((s.get("images") or [{}])[0] or {}).get("original_image_url") or ((s.get("videos") or [{}])[0] or {}).get("video_preview_image_url") \
        or carte.get("original_image_url") or carte.get("video_preview_image_url")
    lien = s.get("link_url") or carte.get("link_url")
    site = urlparse(lien).hostname.removeprefix("www.") if lien and lien.startswith("http") else None
    debut = a.get("start_date")
    return {"id": a["ad_archive_id"], "page": a.get("page_name") or s.get("page_name"), "pageId": a.get("page_id"),
            "debut": time.strftime("%Y-%m-%d", time.gmtime(debut)) if debut else None,
            "jours": round((time.time() - debut) / 86400) if debut else None, "versions": a.get("collation_count") or 1,
            "plateformes": a.get("publisher_platform") or [], "texte": ((s.get("body") or {}).get("text") or carte.get("body") or "")[:800],
            "titre": s.get("title") or carte.get("title"), "bouton": s.get("cta_text"), "lien": lien, "site": site, "image": img,
            "video": bool(s.get("videos") or carte.get("video_hd_url")), "lienMeta": f"https://www.facebook.com/ads/library/?id={a['ad_archive_id']}"}


async def lire_page(url, pubs):
    nav = await navigateur()
    ctx = await nav.new_context(locale="fr-FR", user_agent=UA, viewport={"width": 1400, "height": 1600})
    try:
        page = await ctx.new_page()
        await page.route(re.compile(r".*\.(png|jpg|jpeg|gif|webp|mp4|woff2?)(\?.*)?$"), lambda r: r.abort())
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        for _ in range(5):
            await page.wait_for_timeout(1500)
            html = await page.content()
            if '"collated_results"' in html: break
        extraire(html, pubs)
    except Exception:
        pass
    finally:
        await ctx.close()


# ---------- photos (CLIP) ----------
CLIENT = httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA})


async def charger_image(src):
    try:
        if src.startswith("data:"):
            return Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1]))).convert("RGB")
        r = await CLIENT.get(src)
        return Image.open(io.BytesIO(r.content)).convert("RGB") if r.status_code == 200 else None
    except Exception:
        return None


def empreintes(images):
    with torch.no_grad():
        v = MODELE.get_image_features(**PROC(images=images, return_tensors="pt"))
    v = v / v.norm(dim=-1, keepdim=True)
    return v.numpy()


async def fiche_shopify(lien):
    """Prix, titre et photos de la fiche produit (Shopify : /products/x.js)."""
    try:
        u = urlparse(lien)
        m = re.search(r"/products/([^/?#]+)", u.path)
        if not m: return None
        r = await CLIENT.get(f"{u.scheme}://{u.netloc}/products/{m.group(1)}.js")
        if r.status_code != 200: return {"bloque": r.status_code}
        p = r.json()
        return {"titre": p.get("title"), "prix": (p.get("price") or 0) / 100, "prixBarre": (p.get("compare_at_price") or 0) / 100 or None,
                "photos": ["https:" + x if x.startswith("//") else x for x in (p.get("images") or [])[:4]], "url": f"{u.scheme}://{u.netloc}/products/{m.group(1)}"}
    except Exception:
        return None


class Demande:
    def __init__(self, q, pays="FR", image=None, concurrents=6):
        self.q, self.pays, self.image, self.concurrents = q, pays or "FR", image, concurrents or 6


async def pubs(d):
    q, pays = (d.q or "").strip()[:80], d.pays.upper()[:2]
    if not q: raise ValueError("Produit manquant")
    cle = (q.lower(), pays, (d.image or "")[:200])
    if cle in CACHE and time.time() - CACHE[cle][0] < 86400: return {**CACHE[cle][1], "memoire": True}
    async with VERROU:
        t0, brut = time.time(), {}
        base = f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={pays}&q={quote(q)}"
        variantes = ["&media_type=all&search_type=keyword_unordered", "&media_type=image&search_type=keyword_unordered",
                     "&media_type=video&search_type=keyword_unordered", "&media_type=all&search_type=keyword_exact_phrase"]
        await asyncio.gather(*(lire_page(base + v, brut) for v in variantes))
        trouvees = [propre(a) for a in brut.values()]
        t1 = time.time()
        # Concurrents : les pages qui font le plus de pubs sur ce produit, puis toutes leurs pubs actives.
        compte = {}
        for a in trouvees:
            if a["pageId"]: compte[a["pageId"]] = compte.get(a["pageId"], 0) + 1
        ids = [i for i, _ in sorted(compte.items(), key=lambda x: -x[1])[: max(1, min(d.concurrents, 8))]]
        parPage = {i: {} for i in ids}
        await asyncio.gather(*(lire_page(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&media_type=all&search_type=page&view_all_page_id={i}", parPage[i]) for i in ids))
        t2 = time.time()
        # Photo du membre : ressemblance avec l'image de chaque pub et de chaque fiche produit.
        ref = await charger_image(d.image) if d.image else None
        concurrents = []
        for i in ids:
            l = [propre(a) for a in parPage[i].values()] or [a for a in trouvees if a["pageId"] == i]
            site = next((a["site"] for a in l if a["site"]), None)
            concurrents.append({"pageId": i, "page": l[0]["page"] if l else None, "site": site, "pubs": sorted(l, key=lambda a: -(a["jours"] or 0)),
                                "nbPubs": len(l), "plusAncienne": max([a["jours"] or 0 for a in l] or [0]), "maxVersions": max([a["versions"] for a in l] or [1]),
                                "surLeProduit": compte.get(i, 0)})
        # Fiche du produit cherché : d'abord le lien d'une pub trouvée sur ce produit, sinon une autre pub de la page.
        def lien_fiche(c):
            sur = [a for a in trouvees if a["pageId"] == c["pageId"]] + c["pubs"]
            return next((a["lien"] for a in sur if a["lien"] and "/products/" in a["lien"]), "") or ""
        fiches = await asyncio.gather(*(fiche_shopify(lien_fiche(c)) for c in concurrents))
        for c, f in zip(concurrents, fiches): c["fiche"] = f
        if ref is not None:
            vref = empreintes([ref])[0]
            for c in concurrents:
                srcs = [a["image"] for a in c["pubs"][:12] if a["image"]] + ((c["fiche"] or {}).get("photos") or [])
                imgs = [x for x in await asyncio.gather(*(charger_image(s) for s in srcs)) if x is not None]
                c["ressemblance"] = round(float(np.max(empreintes(imgs) @ vref)) * 100) if imgs else None
            concurrents.sort(key=lambda c: -(c.get("ressemblance") or 0))
        else:
            concurrents.sort(key=lambda c: (-c["plusAncienne"] * min(c["maxVersions"], 5)))
        res = {"q": q, "pays": pays, "pubsTrouvees": len(trouvees), "concurrents": concurrents,
               "pubsProduit": sorted(trouvees, key=lambda a: -(a["jours"] or 0))[:60],
               "temps": {"recherche": round(t1 - t0, 1), "concurrents": round(t2 - t1, 1), "total": round(time.time() - t0, 1)}}
        CACHE[cle] = (time.time(), res)
        if len(CACHE) > 500: CACHE.pop(next(iter(CACHE)))
        return res
