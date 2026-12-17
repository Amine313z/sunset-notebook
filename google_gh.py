"""Robots Google Ads de Monark sur GitHub (17/12/2026, Amine : robots Google GitHub, « le robot se relance 2 h après le blocage »).
Même travail et même rythme lent que le robot du PC (robots_pc/google_lent.py, inchangé) : pour chaque boutique du lot,
  1. balise Google Ads (AW-...) dans sa page d'accueil ;
  2. ses annonces dans la bibliothèque publique de Google (Centre de transparence publicitaire), une requête par boutique,
     une boutique toutes les 70 à 100 secondes.
Trois robots tournent en parallèle (gh1, gh2, gh3), chacun sur sa machine GitHub. Monark leur donne des lots différents
(réservés 1 h 30) et différents de celui du PC.
Au premier signe de blocage (429, page de vérification, réponse qui n'est pas du JSON, réponses vides en série) : arrêt immédiat
et pause de 2 h enregistrée chez Monark pour CE robot. Les passages suivants voient la pause et sortent tout de suite.
Aucun contournement : pas de proxy, pas de navigateur caché, pas de CAPTCHA.
Variables : SERVEUR_URL, SERVEUR_CLE (secrets GitHub), ROBOT (gh1, gh2, gh3), DUREE (secondes, 25 min par défaut).
Aucune clé dans ce fichier (dépôt public).
"""
import html, json, os, random, re, sys, time

import httpx

RPC = "https://adstransparency.google.com/anji/_/rpc/SearchService/SearchCreatives?authuser="
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSE = (70, 100)                                   # même rythme que le PC
DUREE = int(os.environ.get("DUREE", str(25 * 60)))  # un passage toutes les 30 min
N_LOT = int(os.environ.get("N_LOT", "25"))
VIDES_DE_SUITE = 12                                 # 35 % de boutiques sans annonce : 12 vides de suite = Google ne répond plus vraiment
ERREURS_DE_SUITE = 3
JOUR = 86400
ROBOT = re.sub(r"[^a-z0-9_-]", "", os.environ.get("ROBOT", "gh1").lower())[:20] or "gh1"


def log(*a):
    print(time.strftime("%H:%M:%S"), f"[{ROBOT}]", *a, flush=True)


class Bloque(Exception):
    pass


def balise(c, domaine):
    try:
        r = c.get(f"https://{domaine}/", headers={"user-agent": UA}, timeout=20, follow_redirects=True)
    except Exception: return None, None
    if r.status_code != 200: return None, None
    ids = sorted(set(re.findall(r"AW-\d{8,12}", r.text)))
    shopify = "cdn.shopify.com" in r.text or "Shopify.shop" in r.text
    return (ids[0] if ids else ""), ("shopify" if shopify else "autre")


def annonces(c, domaine):
    req = {"2": 40, "3": {"12": {"1": domaine, "2": True}}, "7": {"1": 1}}
    r = c.post(RPC, headers={"user-agent": UA, "content-type": "application/x-www-form-urlencoded", "origin": "https://adstransparency.google.com",
                             "referer": "https://adstransparency.google.com/"}, data={"f.req": json.dumps(req)}, timeout=30, follow_redirects=False)
    if r.status_code != 200 or not r.text.lstrip().startswith("{"):
        raise Bloque(f"réponse {r.status_code} {r.headers.get('location', '')[:60]}")
    return r.json().get("1") or []


def apercu_shopping(c, url):
    """Annonce Shopping : photo et nom du produit, lus dans l'aperçu public de l'annonce."""
    try: r = c.get(url, headers={"user-agent": UA}, timeout=30)
    except Exception: return None
    if r.status_code == 429 or "/sorry/" in r.headers.get("location", ""): raise Bloque(f"aperçu {r.status_code}")
    if r.status_code != 200: return None
    s = html.unescape(r.text.replace("\\x3d", "=").replace("\\x22", '"').replace("\\x26", "&").replace("\\/", "/"))
    m = re.search(r'data-p="%\.@\.\["(https://encrypted-tbn\d\.gstatic\.com/shopping\?q[^"]+)","([^"]{3,200})","([^"]{1,120})"\]\]', s)
    return {"img": m.group(1).replace("\\u003d", "="), "titre": m.group(2)} if m else None


VIDES = set("""the and for with your you our from this that are all new now get shop buy free best off sale more des les une pour avec vos votre nos sur dans aux par est plus und der die das mit für ihr los las con por para del una livraison gratuite offerte shipping order today euros dollars site officiel official store boutique commande achetez découvrez discover voor onze deze vous nous notre wir unsere unser jetzt every just more than here what when were they them their also ihre sind wird""".split())


def produit_site(c, domaine):
    """Un produit de la boutique (photo, nom, prix) lu dans son catalogue public Shopify."""
    try:
        r = c.get(f"https://{domaine}/products.json?limit=8", headers={"user-agent": UA}, timeout=20, follow_redirects=True)
        if r.status_code != 200: return None
        for p in r.json().get("products") or []:
            img = (p.get("images") or [{}])[0].get("src")
            prix = (p.get("variants") or [{}])[0].get("price")
            if img and p.get("title"): return {"titre": p["title"][:120], "img": img, "prix": float(prix) if prix else None, "url": f"https://{domaine}/products/{p.get('handle')}"}
    except Exception: return None
    return None


def mots_cles(textes):
    compte = {}
    for t in textes:
        for m in re.findall(r"[a-zà-ÿ]{4,}", t.lower()):
            if m not in VIDES: compte[m] = compte.get(m, 0) + 1
    return [m for m, _ in sorted(compte.items(), key=lambda x: -x[1])[:12]]


def sec(t):
    try: return int((t or {}).get("1") or 0)
    except Exception: return 0


def resumer(c, cr, maintenant):
    """Même résumé que le robot du PC. Pas d'OCR Windows ici : les textes des annonces texte restent au PC."""
    liste = []
    for a in cr:
        c3 = a.get("3") or {}
        img = re.search(r'src="([^"]+)"', (c3.get("3") or {}).get("2") or "")
        apercu = (c3.get("1") or {}).get("4") or ""
        genre = "shopping" if "itemIds=" in apercu else {1: "texte", 2: "image", 3: "video"}.get(a.get("4"), "image")
        debut, fin = sec(a.get("6")), sec(a.get("7"))
        liste.append({"cr": a.get("2"), "adv": a.get("1"), "nom": a.get("12") or "", "genre": genre, "img": img.group(1) if img else "",
                      "apercu": apercu if genre == "shopping" else "", "debut": debut, "fin": fin,
                      "jours": max(0, (fin - debut) // JOUR) if debut and fin else 0})
    actives = [x for x in liste if x["fin"] and maintenant - x["fin"] < 3 * JOUR]
    fmt = {g: sum(1 for x in actives if x["genre"] == g) for g in ("shopping", "image", "video", "texte")}
    rang = {"shopping": 0, "image": 1, "video": 2, "texte": 3}
    montre, vus, produits, shop_lus = [], set(), [], 0
    for x in sorted(actives, key=lambda x: (rang[x["genre"]], -x["jours"])):
        if x["cr"] in vus: continue
        vus.add(x["cr"])
        if x["genre"] == "shopping" and shop_lus < 2:
            time.sleep(random.uniform(3, 6)); shop_lus += 1
            p = apercu_shopping(c, x["apercu"])
            if p: x["img"], x["titre"] = p["img"], p["titre"]; produits.append(p)
        if x["img"]:
            montre.append({"img": x["img"], "genre": x["genre"], "jours": x["jours"], "titre": x.get("titre", ""), "debut": time.strftime("%Y-%m-%d", time.gmtime(x["debut"])) if x["debut"] else None,
                           "lien": f"https://adstransparency.google.com/advertiser/{x['adv']}/creative/{x['cr']}?region=anywhere"})
        if len(montre) >= 8: break
    noms = {}
    for x in liste: noms[x["nom"]] = noms.get(x["nom"], 0) + 1
    adv = next((x["adv"] for x in liste if x["adv"]), None)
    return {"actives": len(actives), "lues": len(liste), "formats": fmt, "annonces": montre, "produitsGoogle": produits[:4],
            "plusVieille": max([x["jours"] for x in actives] or [0]),
            "premiereAnnonce": time.strftime("%Y-%m-%d", time.gmtime(min(x["debut"] for x in liste if x["debut"]))) if any(x["debut"] for x in liste) else None,
            "nouvelles7j": sum(1 for x in liste if x["debut"] and maintenant - x["debut"] < 7 * JOUR),
            "nouvelles30j": sum(1 for x in liste if x["debut"] and maintenant - x["debut"] < 30 * JOUR),
            "textes": [], "motsCles": mots_cles([p["titre"] for p in produits]),
            "annonceur": max(noms, key=noms.get) if noms else "", "lienGoogle": f"https://adstransparency.google.com/advertiser/{adv}?region=anywhere" if adv else None}


def entetes(cle):
    return {"x-admin-cle": cle, "user-agent": "notebook-runner"}


def envoyer(c, url, cle, lot):
    if not lot: return
    r = c.post(url + "/api/admin/google/boutiques", json={"boutiques": lot}, headers=entetes(cle), timeout=60)
    log("envoi", len(lot), r.status_code, r.text[:80])


def main():
    url, cle = os.environ["SERVEUR_URL"].rstrip("/"), os.environ["SERVEUR_CLE"]
    # Les 3 robots démarrent en même temps : petit décalage pour ne pas frapper Google à la même seconde.
    time.sleep({"gh1": 0, "gh2": 25, "gh3": 50}.get(ROBOT, 0) + random.uniform(0, 20))
    t0, lot, n, vides, erreurs = time.time(), [], 0, 0, 0
    with httpx.Client() as c:
        d = c.get(url + "/api/admin/google/a-lire", params={"robot": ROBOT, "n": N_LOT}, headers=entetes(cle), timeout=90).json()
        if d.get("pause_jusqua"):
            log("en pause (blocage Google) jusqu'à", time.strftime("%d/%m %H:%M UTC", time.gmtime(d["pause_jusqua"] / 1000)), "-", d.get("raison") or ""); return
        log("à lire :", len(d.get("boutiques") or []), "sur", d.get("total"), "| déjà réservées par les autres robots :", d.get("reservees"))
        for b in d.get("boutiques") or []:
            if time.time() - t0 > DUREE: break
            dom = b["domaine"]
            aw, site = balise(c, dom)
            try:
                try:
                    cr = annonces(c, dom); erreurs = 0
                except httpx.HTTPError as e:
                    erreurs += 1
                    if erreurs >= ERREURS_DE_SUITE: raise Bloque(f"{erreurs} erreurs réseau de suite ({type(e).__name__})")
                    log(dom, "| erreur réseau", type(e).__name__); time.sleep(random.uniform(*PAUSE)); continue
                vides = vides + 1 if not cr else 0
                if vides >= VIDES_DE_SUITE: raise Bloque(f"{vides} réponses vides de suite")
                r = resumer(c, cr, int(time.time())) if cr else {"actives": 0, "lues": 0}
            except Bloque as e:
                envoyer(c, url, cle, lot); lot = []
                p = c.post(url + "/api/admin/google/pause", json={"robot": ROBOT, "raison": str(e)}, headers=entetes(cle), timeout=60)
                log("Google bloque :", e, "-> arrêt, pause de 2 h enregistrée", p.status_code); break
            if r.get("actives"): r["produitSite"] = produit_site(c, dom)
            racine = dom.split(".")[0][:5]
            if r.get("motsCles"): r["motsCles"] = [m for m in r["motsCles"] if racine not in m and m not in racine][:10]
            lot.append({"domaine": dom, "niche": b.get("niche"), "pays": b.get("pays"), "balise": aw or None, "site": site, **r}); n += 1
            log(dom, "| balise", aw or "-", "| annonces actives", r["actives"], "/", r["lues"])
            if len(lot) >= 10: envoyer(c, url, cle, lot); lot = []
            time.sleep(random.uniform(*PAUSE))
        envoyer(c, url, cle, lot)
    log("fin du passage :", n, "boutiques")


if __name__ == "__main__":
    main()   # une erreur inattendue fait échouer le job (visible dans GitHub) ; un blocage Google, lui, finit en succès
