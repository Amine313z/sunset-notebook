"""14/12/2026 (Amine) — Produits gagnants : vraie photo du produit, lue sur la page produit de la boutique
(fichier public /products/<produit>.js de Shopify : photo principale, titre, prix). Pas de lecture Meta ici."""
import asyncio, json, os, re
import httpx

URL, CLE = os.environ.get("SERVEUR_URL", "").rstrip("/"), os.environ.get("SERVEUR_CLE", "")
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}
UA = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36", "accept": "application/json"}


async def page_produit(c, url):
    """Page produit publique (comme un visiteur) : balises og:image, og:title et prix affiché."""
    r = await c.get(url, headers={"user-agent": UA["user-agent"], "accept": "text/html"}, timeout=20, follow_redirects=True)
    if r.status_code != 200: return {}
    h = r.text
    meta = lambda k: (re.search(r'<meta[^>]+(?:property|name)=["\']' + k + r'["\'][^>]+content=["\']([^"\']+)', h) or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']' + k + r'["\']', h) or [None, None])[1]
    img, titre, prix = meta("og:image"), meta("og:title"), meta("product:price:amount") or meta("og:price:amount")
    if not img: return {}
    import html as _h
    return {"image": _h.unescape(img), "title": _h.unescape(titre or ""), "variants": [{"price": (prix or "").replace(",", ".")}], "product_type": "", "body_html": _h.unescape(meta("og:description") or "")}


async def lire(c, p, sem):
    """Fichier public /products/<produit>.json ; Shopify limite le rythme (429) : une boutique à la fois, pause, jamais de contournement."""
    u = re.sub(r"[?#].*$", "", p["url"]).rstrip("/") + ".json"
    async with sem:
        try:
            r = await c.get(u, headers=UA, timeout=20, follow_redirects=True)
            await asyncio.sleep(1.5)
            if r.status_code == 429: return {"cle": p["cle"]}   # limite de rythme : on ne force pas, essai au prochain passage
            d = (r.json() or {}).get("product") or {} if r.status_code == 200 else {}
            if not d:   # 15/12/2026 : fiche .json absente (boutique traduite, redirection) : photo et titre publics de la page (og:image)
                d = await page_produit(c, p["url"])
                await asyncio.sleep(1.5)
        except Exception:
            return {"cle": p["cle"]}
    src = lambda x: x.get("src") if isinstance(x, dict) else x if isinstance(x, str) else None
    img = src(d.get("image")) or src((d.get("images") or [None])[0])
    if isinstance(img, str) and img.startswith("//"): img = "https:" + img
    try: prix = float(((d.get("variants") or [{}])[0] or {}).get("price"))
    except Exception: prix = None
    return {"cle": p["cle"], "photo": img if isinstance(img, str) and img.startswith("https://") else None, "titre": d.get("title"), "prix": prix,
            "type": d.get("product_type") or "", "desc": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", d.get("body_html") or "")).strip()[:200]}


async def main():
    if os.environ.get("PHOTOS_ESSAI"):   # essai : adresses données, résultat affiché, rien envoyé au serveur
        async with httpx.AsyncClient(timeout=60) as c:
            sem = asyncio.Semaphore(1)
            res = [await lire(c, {"cle": u, "url": u}, sem) for u in os.environ["PHOTOS_ESSAI"].split()]
        print("RESULTAT", json.dumps(res, ensure_ascii=False), flush=True); return
    async with httpx.AsyncClient(timeout=60) as c:
        prods = (await c.get(URL + "/api/admin/bestus/photos-liste" + ("?tout=1" if os.environ.get("PHOTOS_TOUT") else ""), headers=H)).json().get("produits") or []
        print("produits sans photo :", len(prods), flush=True)
        sem = asyncio.Semaphore(2)
        res = await asyncio.gather(*(lire(c, p, sem) for p in prods))
        print("photos trouvées :", sum(1 for x in res if x.get("photo")), "sur", len(res), flush=True)
        noms = 0
        for i in range(0, len(res), 25):   # 25 par envoi : le serveur écrit le nom français de chacun (une seule demande à l'IA)
            r = await c.post(URL + "/api/admin/bestus/photos", headers=H, json={"liste": res[i:i + 25]}, timeout=120)
            try: noms += r.json().get("noms") or 0
            except Exception: print("envoi :", r.status_code, r.text[:100], flush=True)
        print("noms français écrits :", noms, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
