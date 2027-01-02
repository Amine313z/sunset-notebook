"""Robots Meta GitHub du service (17/12/2026, robots Meta GitHub, « le robot se relance 2 h après le blocage »).
Même travail que le robot du PC (robots_pc/meta_lent.py, inchangé) : pour chaque boutique du lot, une recherche de son adresse dans la
bibliothèque publique de pubs Meta (sans compte, sans connexion), puis le nombre de ses pubs actives et l'âge de la plus vieille sont
envoyés au serveur (même route et même format que le PC : /api/admin/bestus/rendre).
Plusieurs robots tournent en parallèle (meta_gh.yml, une machine GitHub chacun). Le serveur leur donne des lots sans chevauchement
(/api/admin/bestus/meta-lot : boutiques réservées 2 h au nom du robot ; jamais vérifiées d'abord, puis les plus anciennement vérifiées).
Rythme lent, comme le PC : une boutique toutes les 35 à 50 secondes, une seule à la fois. Aucun contournement (pas de proxy, pas de CAPTCHA).
Au premier signe de blocage (3 pages sans données de suite, réponse 429, page de connexion ou de contrôle) : arrêt immédiat, et le serveur
note une pause de 2 h pour ce robot ; les passages suivants s'arrêtent tout de suite jusqu'à la fin de la pause, puis il reprend seul.
"""
import asyncio, json, os, random, re, sys, time
from urllib.parse import quote, urlparse

import httpx
from playwright.async_api import async_playwright

URL, CLE = os.environ.get("SERVEUR_URL", "").rstrip("/"), os.environ.get("SERVEUR_CLE", "")
ROBOT = os.environ.get("ROBOT", "meta-gh-1")
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
# 18/12/2026 (« boost le process ») : passages de 50 min (comme le PC) au lieu de 25 ; 19/12 : rythme 25-35 s pour les trois (essai de 50 min sur meta-gh-2 : 92 lues, aucun blocage).
PAUSE = (25, 35)                                      # secondes entre deux boutiques (comme le PC)
DUREE = int(os.environ.get("DUREE", str(50 * 60)))    # lecture 50 min au plus par passage
MAXI = int(os.environ.get("MAXI", "100"))
HORS = re.compile(r"(^|\.)(leboncoin|amazon|ebay|etsy|aliexpress|temu|cdiscount|fnac|darty|vinted|wish|shein|walmart|target|bestbuy)\.|play\.google|apps\.apple|facebook\.com|instagram\.com|fb\.me|wa\.me|youtube|tiktok\.com")
CONNEXION = re.compile(r"/login|/checkpoint|/two_step|/recover|login\.php", re.I)
VIDES = set("products product new best sale official shop buy now the and for with of to in on by pro max plus".split())


def log(*a): print(time.strftime("%H:%M:%S"), ROBOT, *a, flush=True)


# 18/12/2026 : Meta écrit lui-même le nombre de résultats dans la page. « 0 résultat » = vraie réponse (boutique sans pub), pas un blocage.
ZERO = re.compile(r'"search_results_connection":\{"count":0[,}]')
# 02/01/2027 : la même page donne aussi le vrai total de pubs actives (avant, on s'arrêtait aux 30 premières). Aucune requête de plus, même rythme, mêmes pauses.
TOTAL = re.compile(r'"search_results_connection":\{"count":(\d{1,6})[,}]')


class Blocage(Exception):
    pass


# ---------- lecture de la page Meta (même méthode que robots_pc/meta_lent.py et moteur.py) ----------
def extraire(texte, vers):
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
    site = urlparse(lien).hostname.removeprefix("www.") if lien and lien.startswith("http") and urlparse(lien).hostname else None
    debut = a.get("start_date")
    vid = ((s.get("videos") or [{}])[0] or {}) if s.get("videos") else carte
    return {"id": a["ad_archive_id"], "pageId": str(a.get("page_id") or s.get("page_id") or "") or None, "page": a.get("page_name") or s.get("page_name"),
            "debut": time.strftime("%Y-%m-%d", time.gmtime(debut)) if debut else None,
            "jours": round((time.time() - debut) / 86400) if debut else None, "versions": a.get("collation_count") or 1,
            "texte": ((s.get("body") or {}).get("text") or carte.get("body") or "")[:600],
            "titre": s.get("title") or carte.get("title"), "bouton": s.get("cta_text"), "lien": lien, "site": site, "image": img,
            "video": bool(s.get("videos") or carte.get("video_hd_url")), "videoUrl": vid.get("video_sd_url") or vid.get("video_hd_url") or None,
            "lienMeta": f"https://www.facebook.com/ads/library/?id={a['ad_archive_id']}"}


def creative(a):
    return {k: a.get(k) for k in ("image", "video", "texte", "titre", "jours", "debut", "versions", "bouton", "lien", "lienMeta", "id", "videoUrl")}


def vues(l):
    """Pubs à montrer : moins de 3 mois, avec image. Même page Meta déjà lue, aucune requête de plus."""
    r = [x for x in l if x.get("image") and x.get("jours") is not None and x["jours"] <= 90]
    r.sort(key=lambda a: (a["jours"] < 30, not a.get("videoUrl"), -a["jours"]))
    return [{**creative(x), "pageId": x.get("pageId")} for x in r][:60]


def titre_pub(a):
    m = re.search(r"/products/([^/?#]+)", urlparse(a.get("lien") or "").path)
    mots = [w for w in re.split(r"[^a-z]+", (m.group(1).lower() if m else "")) if len(w) > 2 and w not in VIDES]
    t = " ".join(mots[:6]).title()
    if not t.strip(): t = "" if "{{" in (a.get("titre") or "") else (a.get("titre") or "")
    return t[:120] or None


async def lire(nav, url):
    """Renvoie (données présentes ?, pubs, total écrit par Meta). Lève Blocage sur une réponse 429 ou une page de connexion / de contrôle."""
    ctx = await nav.new_context(locale="fr-FR", user_agent=UA, viewport={"width": 1400, "height": 1600})
    pubs, ok, total = {}, False, None
    try:
        page = await ctx.new_page()
        await page.route(re.compile(r".*\.(png|jpg|jpeg|gif|webp|mp4|woff2?)(\?.*)?$"), lambda r: r.abort())
        rep = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        if rep is not None and rep.status == 429: raise Blocage("réponse 429")
        html = ""
        for _ in range(20):
            await page.wait_for_timeout(500)
            if CONNEXION.search(page.url): raise Blocage("page de connexion ou de contrôle")
            try: html = await page.content()
            except Exception: continue   # la page change encore (redirection Meta) : on attend
            if '"collated_results"' in html or ZERO.search(html): break
        if CONNEXION.search(page.url): raise Blocage("page de connexion ou de contrôle")
        ok = '"collated_results"' in html or bool(ZERO.search(html))
        extraire(html, pubs)
        m = TOTAL.search(html)
        if m: total = int(m.group(1))
    except Blocage:
        raise
    except Exception as e:
        log("erreur page", type(e).__name__, str(e)[:120])
    finally:
        await ctx.close()
    return ok, pubs, total


async def verifier(nav, b):
    hote = urlparse(b["origine"]).hostname.removeprefix("www.")
    ok, brut, total = await lire(nav, f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&q={quote(hote)}&media_type=all&search_type=keyword_unordered")
    l = [p for p in (propre(x) for x in brut.values()) if ((p["site"] or "").removeprefix("www.") == hote or (p["site"] or "").endswith("." + hote)) and not HORS.search(p["site"] or "")]
    l.sort(key=lambda a: -(a["jours"] or 0))
    # Le total compte les pubs qui citent l'adresse : gardé seulement si presque toutes celles qu'on a lues mènent bien à cette boutique.
    if total is not None and (total < len(l) or (brut and len(l) < 0.9 * len(brut))): total = None
    return ok, l, len(brut), total


def resultat(b, l, lues, total=None):
    r = {"origine": b["origine"], "niche": b["niche"], "pays": b.get("pays") or "", "page": l[0]["page"] if l else None,
         "jours": (l[0]["jours"] or 0) if l else 0, "nbPubs": len(l), "lues": lues, "exact": True}
    if total is not None: r["total"] = total
    if l:
        r["pubs"] = [creative(x) for x in l if x.get("image")][:6]
        r["vues"] = vues(l)
        r["produit"] = {"titre": titre_pub(l[0]), "image": l[0]["image"], "url": l[0]["lien"], "lienMeta": l[0]["lienMeta"]}
    return r


async def envoyer(c, lot):
    if not lot: return
    for essai in range(3):
        try:
            rep = await c.post(URL + "/api/admin/bestus/rendre", json={"niches": [], "produits": [], "boutiques": lot}, headers=H, timeout=90)
            log("envoi", len(lot), "boutiques :", rep.status_code)
            if rep.status_code == 200: return
        except Exception as e:
            log("envoi raté", type(e).__name__)
        await asyncio.sleep(20)


async def pause_serveur(c, raison):
    try:
        rep = await c.post(URL + "/api/admin/bestus/meta-pause", json={"robot": ROBOT, "raison": raison}, headers=H, timeout=60)
        log("pause de 2 h notée sur le serveur :", rep.status_code)
    except Exception as e:
        log("pause non notée", type(e).__name__)


async def main():
    if not URL or not CLE: log("SERVEUR_URL / SERVEUR_CLE manquants"); return
    t0, vues, avec, sans, vides, lot = time.time(), 0, 0, 0, 0, []
    async with httpx.AsyncClient() as c:
        rep = await c.get(URL + f"/api/admin/bestus/meta-lot?robot={ROBOT}&n={MAXI}", headers=H, timeout=90)
        d = rep.json()
        if d.get("pause"):
            log("en pause jusqu'à", time.strftime("%d/%m %H:%M UTC", time.gmtime(d["pause"] / 1000)), "(", d.get("raison"), ") : rien à faire"); return
        liste = d.get("boutiques") or []
        log(f"lot : {len(liste)} boutiques")
        # Une même adresse peut être dans plusieurs niches : une seule recherche Meta, un résultat par niche.
        par_hote = {}
        for b in liste:
            if b.get("niche") and urlparse(b.get("origine") or "").hostname: par_hote.setdefault(b["origine"], []).append(b)
        if par_hote: await asyncio.sleep(random.uniform(0, 90))   # les robots ne démarrent pas tous à la même seconde
        async with async_playwright() as pw:
            nav = await pw.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                for origine, bs in par_hote.items():
                    if time.time() - t0 > DUREE: break
                    try:
                        ok, l, lues, total = await verifier(nav, bs[0])
                    except Blocage as e:
                        log("blocage Meta :", e, ": arrêt immédiat")
                        await envoyer(c, lot); lot = []
                        await pause_serveur(c, str(e)); return
                    vues += 1
                    if ok:
                        vides = 0
                        avec, sans = avec + (1 if l else 0), sans + (0 if l else 1)
                        lot += [resultat(b, l, lues, total) for b in bs]
                    else:
                        vides += 1   # on ne sait pas : rien n'est envoyé (jamais notée « sans pub »)
                    log(f"{urlparse(origine).hostname:40} {bs[0]['niche']:16} pubs {len(l) if ok else '?':>3}  total {'-' if total is None else total:>5}  plus vieille {(l[0]['jours'] or 0) if l else 0:>3} j")
                    if vides >= 3:
                        log("Meta ne renvoie plus de données (3 pages de suite) : arrêt immédiat")
                        await envoyer(c, lot); lot = []
                        await pause_serveur(c, "3 pages sans données"); return
                    if len(lot) >= 5: await envoyer(c, lot); lot = []
                    await asyncio.sleep(random.uniform(*PAUSE))
            finally:
                await nav.close()
        await envoyer(c, lot)
    log(f"fin : {vues} lues, {avec} avec pubs, {sans} sans pub, {round((time.time() - t0) / 60)} min")


if __name__ == "__main__":
    try: asyncio.run(main())
    except Exception:
        import traceback; log("ERREUR", traceback.format_exc()[-600:]); sys.exit(1)
