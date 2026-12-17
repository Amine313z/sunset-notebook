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
            "video": bool(s.get("videos") or carte.get("video_hd_url")),
            # 13/12/2026 : adresse de la vidéo (Meta, publique) pour la lire directement dans Monark ; la version légère d'abord.
            "videoUrl": (lambda v: v.get("video_sd_url") or v.get("video_hd_url"))(((s.get("videos") or [{}])[0] or {}) if s.get("videos") else carte) or None,
            "lienMeta": f"https://www.facebook.com/ads/library/?id={a['ad_archive_id']}"}


async def lire_page(url, pubs, defile=0, maxi=200, pret=None):
    """Lit une page de la bibliothèque. defile > 0 : fait défiler la liste pour charger les pubs suivantes
    (réponses de Meta captées au passage) ; s'arrête dès que plus rien n'arrive ou à maxi pubs."""
    nav = await navigateur()
    ctx = await nav.new_context(locale="fr-FR", user_agent=UA, viewport={"width": 1400, "height": 1600})
    suite = []
    async def capter(r):
        try:
            if "graphql" in r.url and r.request.method == "POST":
                t = await r.text()
                if '"collated_results"' in t: suite.append(t)
        except Exception:
            pass
    try:
        page = await ctx.new_page()
        page.on("response", lambda r: asyncio.ensure_future(capter(r)))
        await page.route(re.compile(r".*\.(png|jpg|jpeg|gif|webp|mp4|woff2?)(\?.*)?$"), lambda r: r.abort())
        rep = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        # 17/12/2026 (Amine : robots Meta GitHub) : signe de blocage (réponse 429, page de connexion ou de contrôle) gardé pour bestus.py.
        if (rep is not None and rep.status == 429) or re.search(r"/login|/checkpoint|login\.php", page.url):
            ETAT["signe"] = "réponse 429" if rep is not None and rep.status == 429 else "page de connexion ou de contrôle"
        html = ""
        for _ in range(16):                       # 13/12/2026 : contrôle toutes les 0,5 s au lieu de 1,5 s
            await page.wait_for_timeout(500)
            html = await page.content()
            if '"collated_results"' in html: break
        extraire(html, pubs)
        if pret: asyncio.ensure_future(pret())   # 13/12/2026 : 1er affichage dès la 1re page lue (≈ 5 s)
        vides = 0
        for _ in range(defile):
            if len(pubs) >= maxi: break
            avant = len(pubs)
            await page.mouse.wheel(0, 20000)
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            for _ in range(8):                    # attend la réponse de Meta (2 s au plus)
                await page.wait_for_timeout(250)
                while suite: extraire(suite.pop(0), pubs)
                if len(pubs) > avant: break
            vides = vides + 1 if len(pubs) == avant else 0
            if vides >= 2: break                  # fin de la liste
    except Exception:
        pass
    finally:
        while suite: extraire(suite.pop(0), pubs)
        await ctx.close()


# ---------- portée UE (« Couverture ») ----------
# Meta publie, pour chaque pub diffusée dans l'UE, le nombre estimé de comptes qui l'ont vue au moins une fois
# (Digital Services Act ; champ eu_total_reach de l'API). Rien hors UE. Ni ventes ni conversions : jamais publiées.
PAYS_UE = {"FR", "BE", "DE", "ES", "IT", "NL"}
async def couverture(id_pub, pays, trace=False):
    nav = await navigateur()
    ctx = await nav.new_context(locale="fr-FR", user_agent=UA, viewport={"width": 1400, "height": 1600})
    try:
        page = await ctx.new_page()
        await page.route(re.compile(r".*\.(png|jpg|jpeg|gif|webp|mp4|woff2?)(\?.*)?$"), lambda r: r.abort())
        await page.goto(f"https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country={pays}&id={id_pub}", wait_until="domcontentloaded", timeout=45000)
        boite = page.locator("[role=dialog]", has_text=str(id_pub)).first
        await boite.get_by_text(re.compile(r"^(Voir les détails de la publicité|See ad details)$")).first.click(timeout=25000)
        details = page.locator("[role=dialog]", has_text=re.compile("Transparence par lieu|transparency by location", re.I)).last
        await details.get_by_text(re.compile("^(Transparence par lieu|.*transparency by location)$", re.I)).first.click(timeout=25000)
        await details.get_by_text(re.compile(r"^(Couverture|Reach)$")).first.wait_for(timeout=25000)
        txt = await details.inner_text()
        m = re.search(r"(?:Couverture|Reach)\n([\d\s\u00a0\u202f,.]+)\n", txt)
        if trace and not m: print(txt[:1500])
        return int(re.sub(r"\D", "", m.group(1))) if m else None
    except Exception as e:
        if trace: print("ERREUR", type(e).__name__, str(e)[:300])
        return None
    finally:
        await ctx.close()


# ---------- photos (CLIP) ----------
CLIENT = httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA})


async def charger_image(src):
    # 15/12/2026 : les images minuscules (pixel de suivi, icône) faisaient planter la comparaison (« mean must have 1 elements ») : ignorées.
    im = await _charger_image(src)
    return im if im is not None and min(im.size) >= 32 else None


async def _charger_image(src):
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


DEVISES = {"FR": "EUR", "BE": "EUR", "DE": "EUR", "ES": "EUR", "IT": "EUR", "NL": "EUR", "CH": "CHF", "CA": "CAD", "US": "USD", "GB": "GBP", "AU": "AUD"}

async def fiche_shopify(lien, pays="FR"):
    """Prix, titre et photos de la fiche produit (Shopify : /products/x.js), dans la devise du pays visé si la boutique la propose.
    Le robot tourne aux États-Unis : sans ce réglage, les boutiques multi-devises montrent leur prix en dollars."""
    try:
        u = urlparse(lien)
        m = re.search(r"/products/([^/?#]+)", u.path)
        if not m: return None
        base, dev = f"{u.scheme}://{u.netloc}", DEVISES.get(pays, "EUR")
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA}) as c:
            if pays == "ALL":   # tous les pays : prix dans la devise de la boutique elle-même
                r = await c.get(f"{base}/products/{m.group(1)}.js")
            else:
                await c.post(base + "/cart/update.js", json={"currency": dev, "country": pays})
                r = await c.get(f"{base}/products/{m.group(1)}.js?currency={dev}&country={pays}")
            if r.status_code != 200: return {"bloque": r.status_code}
            p = r.json()
            panier = await c.get(base + "/cart.js")
            devise = (panier.json() or {}).get("currency") if panier.status_code == 200 else None
        import html as _h
        return {"titre": _h.unescape(p.get("title") or "") or None, "devise": devise, "prix": (p.get("price") or 0) / 100, "prixBarre": (p.get("compare_at_price") or 0) / 100 or None,
                "photos": ["https:" + x if x.startswith("//") else x for x in (p.get("images") or [])[:4]], "url": f"{u.scheme}://{u.netloc}/products/{m.group(1)}"}
    except Exception:
        return None


async def fiche_page(lien):
    """13/12/2026 : fiche de n'importe quelle boutique (Shopify, WooCommerce, Wix, YouCan, page de vente…) :
    lecture publique de la page, données produit standard (schema.org Product, balises og:/product:). Si la page refuse, on s'arrête."""
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "fr,en;q=0.8"}) as c:
            r = await c.get(lien)
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""): return {"bloque": r.status_code}
        h = r.text[:1_500_000]
        titre = prix = devise = None; photos = []
        for bloc in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', h, re.S | re.I):
            try: d = json.loads(bloc.strip())
            except Exception: continue
            pile = d if isinstance(d, list) else [d]
            while pile:
                x = pile.pop(0)
                if isinstance(x, dict):
                    if "@graph" in x: pile += x["@graph"] if isinstance(x["@graph"], list) else [x["@graph"]]
                    t = x.get("@type"); t = t if isinstance(t, list) else [t]
                    if "Product" in t:
                        titre = titre or x.get("name")
                        im = x.get("image"); im = im if isinstance(im, list) else [im]
                        photos += [(i.get("url") if isinstance(i, dict) else i) for i in im if i]
                        o = x.get("offers"); o = (o[0] if isinstance(o, list) and o else o) or {}
                        if isinstance(o, dict):
                            prix = prix or o.get("price") or o.get("lowPrice"); devise = devise or o.get("priceCurrency")
        def meta(k):
            m = re.search(r'<meta[^>]+(?:property|name)=["\']' + re.escape(k) + r'["\'][^>]*content=["\']([^"\']+)', h, re.I) or \
                re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\']' + re.escape(k) + r'["\']', h, re.I)
            return m.group(1) if m else None
        titre = titre or meta("og:title")
        prix = prix or meta("product:price:amount") or meta("og:price:amount")
        devise = devise or meta("product:price:currency") or meta("og:price:currency")
        if meta("og:image"): photos.append(meta("og:image"))
        photos = list(dict.fromkeys(("https:" + x if str(x).startswith("//") else str(x)) for x in photos if x))[:4]
        try: prix = float(str(prix).replace(",", ".")) if prix not in (None, "") else None
        except ValueError: prix = None
        if titre and str(titre).startswith("http"): titre = None
        if prix and devise in ("TND", "KWD", "BHD", "OMR") and prix >= 1000: prix = prix / 1000   # prix en millimes
        if not (titre or photos): return None
        import html as _h
        return {"titre": _h.unescape(titre or "").strip() or None, "devise": devise, "prix": prix, "prixBarre": None, "photos": photos, "url": str(r.url), "page": True}
    except Exception:
        return None


PAS_BOUTIQUE = re.compile(r"(^|\.)(whatsapp\.com|wa\.me|m\.me|messenger\.com|facebook\.com|instagram\.com|fb\.me|tiktok\.com|youtube\.com|linktr\.ee|t\.me|bit\.ly)$")
TLD_PAYS = {"quebec": "CA", "in": "IN", "ma": "MA", "pk": "PK", "bd": "BD", "tn": "TN", "dz": "DZ", "ae": "AE", "sa": "SA", "eg": "EG", "br": "BR", "mx": "MX", "za": "ZA", "ng": "NG", "fr": "FR", "be": "BE", "ch": "CH", "de": "DE", "at": "DE", "es": "ES", "it": "IT", "nl": "NL", "uk": "GB", "ca": "CA", "au": "AU", "nz": "NZ", "sg": "SG", "ph": "PH", "my": "MY", "jp": "JP", "kr": "KR", "pt": "PT", "pl": "PL", "se": "SE", "dk": "DK", "ie": "IE"}
DEV_PAYS = {"INR": "IN", "MAD": "MA", "PKR": "PK", "BDT": "BD", "TND": "TN", "DZD": "DZ", "AED": "AE", "SAR": "SA", "EGP": "EG", "BRL": "BR", "MXN": "MX", "ZAR": "ZA", "NGN": "NG", "USD": "US", "GBP": "GB", "CAD": "CA", "AUD": "AU", "CHF": "CH", "NZD": "NZ", "SGD": "SG", "PHP": "PH", "MYR": "MY", "JPY": "JP", "KRW": "KR", "SEK": "SE", "DKK": "DK", "PLN": "PL"}
MOTS_LANGUE = {"FR": r"\b(le|la|les|des|vous|votre|pour|avec|est|une|et)\b", "DE": r"\b(der|die|das|und|sie|ihr|mit|für|ist|nicht)\b",
               "ES": r"\b(el|los|las|para|con|usted|tu|es|una|y)\b", "IT": r"\b(il|gli|per|con|che|una|sono|tuo|di)\b", "EN": r"\b(the|and|your|you|with|for|is|this|our)\b"}
def langue_pubs(textes):
    """Langue des pubs d'une boutique (quand son pays est inconnu) : simple comptage de petits mots courants."""
    t = " ".join(textes).lower()[:4000]
    n = {k: len(re.findall(v, t)) for k, v in MOTS_LANGUE.items()}
    k = max(n, key=n.get); return k if n[k] >= 3 else None

# 13/12/2026 (Amine : « que de l'anglais ou l'Europe ») : en recherche « tous pays », seuls les marchés anglophones et européens comptent.
TLD_OK = set("eu fr be de es it nl pt ch at lu ie uk gb se no dk fi pl cz sk hu ro bg gr hr si ee lv lt is mt cy us ca au nz co io ai me tv gg so cc to".split())
DEV_OK = set("EUR GBP USD CAD AUD NZD CHF SEK NOK DKK PLN CZK HUF RON BGN ISK".split())
ECRITURE_HORS = re.compile(r"[\u0590-\u08FF\u0900-\u0DFF\u0E00-\u0FFF\u0400-\u04FF\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]")

NOM_HORS = re.compile(r"afri|maroc|morocc|tunis|alger|algeri|dzair|egypt|misr|dubai|emirat|ksa|saudi|qatar|kuwait|oman|bahrain|jordan|liban|leban|iraq|libya|senegal|ivoire|cameroun|nigeria|ghana|kenya|india|pakistan|bangla")

def marche_vise(a):
    """Pub d'un marché anglophone ou européen : écrite en alphabet latin et boutique sans adresse d'un autre pays (.ma, .tn, .sa…)."""
    t = " ".join(x for x in [a.get("texte") or "", a.get("titre") or ""] if "{{" not in x)
    lettres = [c for c in t if c.isalpha()]
    if lettres and len(ECRITURE_HORS.findall(t)) > 0.1 * len(lettres): return False
    h = (urlparse(a.get("lien") or "").hostname or a.get("site") or "").lower()
    fin = h.rsplit(".", 1)[-1] if "." in h else ""
    if NOM_HORS.search(h): return False
    return not (len(fin) == 2 and fin not in TLD_OK)

def pays_boutique(site, devise=None):
    """Pays probable d'une boutique : fin de l'adresse (.fr, .co.uk…), sinon sa devise ; euros sans adresse nationale = « EU »."""
    h = (urlparse(site if "//" in (site or "") else "https://" + (site or "")).hostname or "").lower()
    fin = h.rsplit(".", 1)[-1] if "." in h else ""
    if fin in TLD_PAYS: return TLD_PAYS[fin]
    if devise in DEV_PAYS: return DEV_PAYS[devise]
    if devise == "EUR": return "EU"
    return None


# ---- Pertinence : une pub ne compte que si le produit est écrit dedans (titre, texte ou adresse de la fiche).
# La recherche Meta « sans ordre » ramène aussi des pubs où les mots sont cachés (pubs catalogue, autres produits).
import unicodedata
VIDES = set("de du des la le les un une d l a au aux en et pour par sur avec sans the for of with and an to in on my your anti pro kit set new nouveau nouvelle best top premium".split())
HORS_BOUTIQUE = re.compile(r"(^|\.)(leboncoin|amazon|ebay|etsy|aliexpress|temu|cdiscount|fnac|darty|vinted|wish|shein|walmart|target|bestbuy)\.|play\.google|apps\.apple|facebook\.com|instagram\.com|fb\.me|wa\.me|youtube|tiktok\.com")

def norm(t):
    t = unicodedata.normalize("NFD", str(t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")

def racines(q):
    mots = [m for m in re.split(r"[^a-z0-9]+", norm(q)) if m and m not in VIDES and (len(m) >= 3 or m.isdigit())]
    return [m[:5] if len(m) > 5 else m.rstrip("sx") or m for m in mots]

def score_texte(rac, texte):
    if not rac: return 0
    t = " " + re.sub(r"[^a-z0-9]+", " ", norm(texte)) + " "
    return sum(1 for r in rac if (" " + r) in t) / len(rac)

def seuil(rac):
    n = len(rac)
    return 1.0 if n <= 2 else (n - 1) / n

# racs = liste de jeux de racines (nom du membre + noms des vendeurs) : une pub compte si l'un d'eux y est.
def contient(racs, txt):
    return any(score_texte(r, txt) >= seuil(r) - 1e-9 for r in racs if r)

def pertinente(a, racs):
    lien = urlparse(a.get("lien") or "").path.replace("-", " ").replace("_", " ")
    txt = " ".join(x for x in [a.get("titre") or "", a.get("texte") or "", lien] if "{{" not in x)
    return contient(racs, txt)

def en_bloc(r, texte):
    """Les mots du produit sont proches (fenêtre = nombre de mots + 2), pas éparpillés :
    « lampe coucher de soleil » oui ; « lampe solaire qui s'allume au coucher du soleil » non."""
    if len(r) <= 1: return score_texte(r, texte) >= 1
    mots = re.sub(r"[^a-z0-9]+", " ", norm(texte)).split()
    k = len(r); larg = len(r) + 2
    pos = [(i, j) for i, m in enumerate(mots) for j, x in enumerate(r) if m.startswith(x)]
    for i0, _ in pos:
        if len({j for i, j in pos if i0 <= i < i0 + larg}) >= k: return True
    return False

def contient_bloc(racs, txt):
    return any(en_bloc(r, txt) for r in racs if r)

def forte(a, racs):
    """Le produit est au premier plan de la pub : titre, adresse de la fiche ou début du texte (pas un mot perdu plus bas)."""
    lien = urlparse(a.get("lien") or "").path.replace("-", " ").replace("_", " ")
    parts = [x for x in [a.get("titre") or "", lien, (a.get("texte") or "")[:220]] if "{{" not in x]
    return any(contient_bloc(racs, x) for x in parts)

def site_de(a):
    s = (a.get("site") or "").lower()
    return None if not s or HORS_BOUTIQUE.search(s) else s


async def noter_photos(concurrents, ref):
    """Ressemblance de la photo du membre avec chaque boutique (pubs sur le produit + fiche), toutes en même temps."""
    vref = empreintes([ref])[0]
    listes = [list(dict.fromkeys([a["image"] for a in c["pubs"] if a.get("image") and a.get("surProduit")][:6] + ((c.get("fiche") or {}).get("photos") or [])[:2] + [a["image"] for a in c["pubs"][:2] if a.get("image")])) for c in concurrents]
    plat = [(k, u) for k, l in enumerate(listes) for u in l]
    ims = await asyncio.gather(*(charger_image(u) for _, u in plat))
    ok = [(k, im) for (k, _), im in zip(plat, ims) if im is not None]
    meil = {}
    for j in range(0, len(ok), 64):
        bloc = ok[j:j + 64]
        sc = empreintes([im for _, im in bloc]) @ vref
        for (k, _), v in zip(bloc, sc): meil[k] = max(meil.get(k, -1), float(v))
    for k, c in enumerate(concurrents):
        c["ressemblance"] = round(meil[k] * 100) if k in meil else None


async def photo_seule(base, image):
    """13/12/2026 : produit déjà analysé (moins de 24 h) : seule la photo du membre est comparée, quelques secondes."""
    t0 = time.time()
    ref = await charger_image(image)
    res = json.loads(json.dumps(base))
    res.pop("memoire", None); res.pop("partiel", None)
    if ref is not None and res.get("concurrents"):
        await noter_photos(res["concurrents"], ref)
        res["concurrents"].sort(key=lambda c: -(c.get("ressemblance") or 0))
    res["temps"] = {**(res.get("temps") or {}), "photo": round(time.time() - t0, 1), "total": round(time.time() - t0, 1)}
    res["depuisMemoire"] = True
    return res


class Demande:
    def __init__(self, q, pays="FR", image=None, concurrents=6, variantes=None):
        self.q, self.pays, self.image, self.concurrents = q, pays or "FR", image, concurrents or 6
        self.variantes = [str(v)[:50] for v in (variantes or []) if v][:3]
        self.partiel = None   # 13/12/2026 : fonction async appelée avec un 1er résultat (avant l'ouverture des annonceurs)


async def borne(coros, delai):
    """15/12/2026 : une étape ne dure jamais plus de « delai » secondes ; les pages lentes sont arrêtées, ce qui est déjà lu est gardé."""
    t = [asyncio.ensure_future(c) for c in coros]
    if not t: return
    _, reste = await asyncio.wait(t, timeout=delai)
    for x in reste: x.cancel()
    if reste: await asyncio.wait(reste, timeout=5)


async def pubs(d):
    q, pays = (d.q or "").strip()[:80], d.pays.upper()[:3]
    if not q: raise ValueError("Produit manquant")
    cle = (q.lower(), pays, (d.image or "")[:200], tuple(d.variantes))
    if cle in CACHE and time.time() - CACHE[cle][0] < 86400: return {**CACHE[cle][1], "memoire": True}
    async with VERROU:
        t0, brut = time.time(), {}
        base = f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={pays}&q={quote(q)}"
        variantes = ["&media_type=all&search_type=keyword_unordered", "&media_type=image&search_type=keyword_unordered",
                     "&media_type=video&search_type=keyword_unordered", "&media_type=all&search_type=keyword_exact_phrase"]
        autres = [f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={pays}&q={quote(v)}&media_type=all&search_type=keyword_unordered" for v in d.variantes]
        r0 = racines(q)
        rac = [r0] + [r for r in (racines(v) for v in d.variantes) if len(r) >= min(2, len(r0))]
        envoye = {"ok": False}
        async def envoyer_partiel(instant, force=False):
            """1er affichage : les annonceurs trouvés avec leurs pubs sur le produit (triés par ressemblance si photo)."""
            if envoye["ok"] or not d.partiel: return
            try:
                tr = [propre(a) for a in instant.values()]
                for a in tr: a["surProduit"] = pertinente(a, rac)
                tr = [a for a in tr if a["surProduit"] and (pays != "ALL" or marche_vise(a))]
                prem = {}
                for a in tr:
                    st = site_de(a)
                    if not st or PAS_BOUTIQUE.search(st): continue
                    g = prem.setdefault(st, {"pageId": a["pageId"], "pages": [a["pageId"]], "page": a["page"], "site": st, "pubs": [], "fiche": None, "pays": None})
                    g["pubs"].append(a)
                if not prem or envoye["ok"] or (len(prem) < 3 and not force): return   # au moins 3 concurrents, sinon la page suivante
                envoye["ok"] = True
                lc = []
                for g in prem.values():
                    l = sorted(g["pubs"], key=lambda a: -(a["jours"] or 0))
                    lc.append({**g, "pubs": l, "nbPubs": len(l), "surLeProduit": len(l), "plusAncienne": max([a["jours"] or 0 for a in l] or [0]),
                               "maxVersions": max([a["versions"] for a in l] or [1])})
                lc.sort(key=lambda c: -(c["surLeProduit"] + c["plusAncienne"] / 30 * min(c["maxVersions"], 5)))
                lc = lc[:20]
                if d.image:
                    ref0 = await charger_image(d.image)
                    if ref0 is not None:
                        await noter_photos(lc, ref0)
                        lc.sort(key=lambda c: -(c.get("ressemblance") or 0))
                await d.partiel({"q": q, "pays": pays, "variantes": d.variantes, "pubsTrouvees": len(tr), "pubsLues": len(instant), "concurrents": lc,
                                 "pubsProduit": sorted(tr, key=lambda a: -(a["jours"] or 0))[:60], "partiel": True,
                                 "temps": {"recherche": round(time.time() - t0, 1), "total": round(time.time() - t0, 1)}})
            except Exception as e:
                envoye["ok"] = False
                print("partiel :", type(e).__name__, e, flush=True)
        urls = [base + v for v in variantes] + autres
        await borne([lire_page(u, brut, defile=6, pret=(lambda: envoyer_partiel(dict(brut)))) for u in urls], 16)
        trouvees = [propre(a) for a in brut.values()]
        for a in trouvees: a["surProduit"] = pertinente(a, rac)
        lues = len(trouvees)
        trouvees = [a for a in trouvees if a["surProduit"] and (pays != "ALL" or marche_vise(a))]
        t1 = time.time()
        # Concurrents : les pages (vraies boutiques) qui font le plus de pubs sur ce produit, puis toutes leurs pubs actives.
        compte = {}
        for a in trouvees:
            if a["pageId"] and site_de(a): compte[a["pageId"]] = compte.get(a["pageId"], 0) + 1
        ids = [i for i, _ in sorted(compte.items(), key=lambda x: -x[1])[: (25 if pays == "ALL" else max(1, min(d.concurrents + 6, 16)))]]
        if not envoye["ok"]: await envoyer_partiel(dict(brut), True)   # aucune page n'avait encore de concurrent : 1er affichage maintenant
        parPage = {i: {} for i in ids}
        sem_p = asyncio.Semaphore(25)             # 13/12/2026 : toutes les pages d'annonceurs en même temps (une vague, ~3 fois plus vite)
        async def lire_annonceur(i):
            async with sem_p: await lire_page(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&media_type=all&search_type=page&view_all_page_id={i}", parPage[i], defile=1, maxi=60)
        await borne([lire_annonceur(i) for i in ids], 15)
        t2 = time.time()
        # Photo du membre : ressemblance avec l'image de chaque pub et de chaque fiche produit.
        ref = await charger_image(d.image) if d.image else None
        # Une boutique = un site : ses différentes pages Facebook sont réunies.
        parSite = {}
        for i in ids:
            l = [propre(a) for a in parPage[i].values()] + [a for a in trouvees if a["pageId"] == i]
            for a in l: a["surProduit"] = pertinente(a, rac)
            site = next((site_de(a) for a in l if a["surProduit"] and site_de(a)), None) or next((site_de(a) for a in l if site_de(a)), None)
            if not site or PAS_BOUTIQUE.search(site): continue   # WhatsApp, Messenger, réseaux : pas une boutique
            g = parSite.setdefault(site, {"pageId": i, "page": next((a["page"] for a in l if a["page"]), None), "site": site, "pubs": {}, "pages": []})
            g["pages"].append(i)
            for a in l: g["pubs"].setdefault(a["id"], a)
        concurrents = []
        for g in parSite.values():
            l = list(g["pubs"].values()); sur = [a for a in l if a["surProduit"]]
            if not sur: continue
            concurrents.append({"pageId": g["pageId"], "pages": g["pages"], "page": g["page"], "site": g["site"],
                                "pubs": sorted(l, key=lambda a: (not a["surProduit"], -(a["jours"] or 0))),
                                "nbPubs": len(l), "plusAncienne": max([a["jours"] or 0 for a in sur] or [0]), "maxVersions": max([a["versions"] for a in sur] or [1]),
                                "surLeProduit": len(sur)})
        concurrents.sort(key=lambda c: -c["surLeProduit"])
        concurrents = concurrents[: (22 if pays == "ALL" else max(1, min(d.concurrents + 2, 10)))]
        # Fiche du produit cherché : d'abord le lien d'une pub trouvée sur ce produit, sinon une autre pub de la page.
        # Fiche : liens des pubs sur le produit d'abord ; on garde la 1re fiche dont le titre parle du produit (3 essais).
        async def fiche_de(c):
            liens = list(dict.fromkeys(a["lien"] for a in c["pubs"] if a["surProduit"] and a["lien"] and not PAS_BOUTIQUE.search(urlparse(a["lien"]).netloc)))
            liens = (sorted(liens, key=lambda l: "/products/" not in l))[:3]
            premiere = None
            for l in liens:
                f = await fiche_shopify(l, pays) if "/products/" in l else None
                if not f or f.get("bloque"): f = await fiche_page(l)   # hors Shopify, ou fiche .js refusée
                if not f or f.get("bloque"): continue
                tf = (f.get("titre") or "") + " " + urlparse(f.get("url") or "").path.replace("-", " ")
                f["pertinente"] = any(en_bloc(r, f.get("titre") or "") or en_bloc(r, urlparse(f.get("url") or "").path.replace("-", " ")) for r in rac if r)
                if f["pertinente"]: return f
                premiere = premiere or f
            return premiere
        async def fiche_bornee(c):
            try: return await asyncio.wait_for(fiche_de(c), 12)
            except Exception: return None
        fiches = await asyncio.gather(*(fiche_bornee(c) for c in concurrents))
        for c, f in zip(concurrents, fiches):
            c["fiche"] = f; c["pays"] = pays_boutique(c.get("site") or "", (f or {}).get("devise")) if pays == "ALL" else pays
            if pays == "ALL" and not c["pays"]: c["langue"] = langue_pubs([(a.get("texte") or "") + " " + (a.get("titre") or "") for a in c["pubs"][:10]])
        if pays == "ALL":   # prix en dirhams, dinars, roupies… : boutique hors des marchés visés
            concurrents = [c for c in concurrents if not ((c.get("fiche") or {}).get("devise") and (c["fiche"]["devise"] not in DEV_OK))
                           and sum(marche_vise(a) for a in c["pubs"][:10]) >= min(len(c["pubs"][:10]), 10) / 2]
        # Une boutique ne reste que si le produit est au premier plan d'une de ses pubs, si sa fiche en parle,
        # ou si au moins un quart de ses pubs portent dessus (sinon : un mot cité au passage, autre métier).
        concurrents = [c for c in concurrents if any(forte(a, rac) for a in c["pubs"] if a["surProduit"])
                       or (c.get("fiche") or {}).get("pertinente") or c["surLeProduit"] >= 0.25 * c["nbPubs"]]
        if ref is not None:
            await noter_photos(concurrents, ref)
            concurrents.sort(key=lambda c: -(c.get("ressemblance") or 0))
        else:
            # 13/12/2026 : ce qui marche d'abord (même règle que Monark), pour que les 20 gardés soient des preuves et pas des tests.
            def rang(c):
                j, n, v = c["plusAncienne"] or 0, c["surLeProduit"] or c["nbPubs"] or 0, c["maxVersions"] or 1
                return 0 if (j >= 90 or (j >= 30 and n >= 5)) else 1 if (n >= 3 or (j >= 30 and (v >= 2 or n >= 2))) else 2
            concurrents.sort(key=lambda c: (rang(c), -(c["surLeProduit"] + c["plusAncienne"] / 30 * min(c["maxVersions"], 5))))
        concurrents = concurrents[: (20 if pays == "ALL" else max(1, min(d.concurrents, 8)))]
        # Portée UE des pubs candidates au classement best-sellers (sur le produit, 30 jours ou plus), 10 au plus.
        if pays in PAYS_UE:
            cand, vus = [], set()
            for a in sorted((a for c in concurrents for a in c["pubs"] if a["surProduit"] and (a["jours"] or 0) >= 30), key=lambda a: -(a["jours"] or 0)):
                if a["id"] not in vus: vus.add(a["id"]); cand.append(a)
            cand = cand[:10]
            sem = asyncio.Semaphore(4)
            async def une(a):
                async with sem: a["couverture"] = await couverture(a["id"], pays)
            await asyncio.gather(*(une(a) for a in cand))
            # 2e essai, deux à la fois, pour celles ratées sous la charge (page Meta lente).
            sem = asyncio.Semaphore(2)
            await asyncio.gather(*(une(a) for a in cand if a.get("couverture") is None))
        res = {"q": q, "pays": pays, "variantes": d.variantes, "pubsTrouvees": len(trouvees), "pubsLues": lues, "concurrents": concurrents,
               "pubsProduit": sorted(trouvees, key=lambda a: -(a["jours"] or 0))[:60],
               "temps": {"recherche": round(t1 - t0, 1), "concurrents": round(t2 - t1, 1), "total": round(time.time() - t0, 1)}}
        CACHE[cle] = (time.time(), res)
        if len(CACHE) > 500: CACHE.pop(next(iter(CACHE)))
        return res
