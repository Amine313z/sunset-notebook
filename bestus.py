"""Best-sellers des États-Unis : pubs Meta actives depuis longtemps, par niche, et présence du même produit en Europe.
Lecture de la bibliothèque publique de pubs (même méthode que moteur.py). Rien n'est acheté, aucune connexion.
Utilisation : python bestus.py [niches séparées par des virgules] -> bestus.json (ENVOYER=1 : envoi au serveur Monark)
"""
import asyncio, json, os, random, re, sys, time
from urllib.parse import quote, urlparse

import httpx, numpy as np
import moteur

# Mots de recherche US par niche (anglais). Choix Monark (à valider) : larges, pour ramener des produits variés.
NICHES = {
    "maison": ["home gadget", "home organization", "led lamp", "cleaning tool"],
    "cuisine": ["kitchen gadget", "kitchen tool", "cooking gadget", "kitchen organizer"],
    "animaux": ["dog accessories", "cat toy", "pet grooming", "dog toy", "pet hair remover"],
    "beaute": ["face massager", "hair tool", "beauty device"],
    "sport": ["home workout", "fitness equipment", "posture"],
    "voiture": ["car accessories", "car gadget", "car cleaning", "car organizer"],
    "bebe": ["baby essentials", "baby gadget", "baby sleep", "toddler toy"],
    "gadgets": ["useful gadget", "tech gadget", "phone accessories", "smart gadget"],
    "bureau": ["desk accessories", "gaming accessories", "desk setup", "office gadget"],
    "jardin": ["garden tool", "outdoor solar light", "garden gadget", "backyard"],
    "sommeil": ["sleep pillow", "neck pillow", "sleep better"],
}
NICHES["mode"] = ["women accessories", "jewelry", "handbag", "women clothing", "sunglasses"]
# Mêmes niches lues en France (boutiques de Concurrents).
NICHES_FR = {
    "maison": ["rangement maison", "lampe led", "nettoyage maison"], "cuisine": ["ustensile cuisine", "gadget cuisine"],
    "animaux": ["accessoire chien", "jouet chat"], "beaute": ["appareil visage", "brosse cheveux"], "sport": ["fitness maison", "correcteur posture"],
    "voiture": ["accessoire voiture"], "bebe": ["accessoire bébé"], "gadgets": ["gadget utile"], "bureau": ["accessoire bureau", "accessoire gaming"],
    "jardin": ["outil jardin", "lampe solaire"], "sommeil": ["oreiller", "coussin cervical"], "mode": ["bijoux femme", "sac à main"],
}
# Niche du robot -> niche de l'annuaire de Concurrents.
ANNUAIRE = {"maison": "maison", "cuisine": "cuisine", "animaux": "animaux", "beaute": "beaute-outils", "sport": "sport-fitness", "voiture": "voiture",
            "bebe": "bebe", "gadgets": "gadgets-tech", "bureau": "bureau-gaming", "jardin": "jardin", "sommeil": "maison", "mode": "mode-accessoires"}
# Mots en plus, lus seulement pour remplacer les boutiques masquées d'une niche (une recherche US + une FR par tour).
PLUS = {
    "maison": [("bathroom organizer", "accessoire salle de bain"), ("home decor lamp", "décoration maison"), ("shower head", "pommeau de douche"), ("storage box", "boîte de rangement"), ("night light", "veilleuse"), ("towel", "serviette microfibre")],
    "cuisine": [("kitchen organizer", "rangement cuisine"), ("knife set", "couteau cuisine"), ("coffee", "accessoire café"), ("food storage", "boîte conservation"), ("blender", "blender portable")],
    "animaux": [("dog bed", "panier chien"), ("cat litter", "litière chat"), ("dog harness", "harnais chien"), ("pet hair", "poils animaux"), ("cat tree", "arbre à chat")],
    "beaute-outils": [("skincare device", "appareil soin visage"), ("hair dryer brush", "brosse soufflante"), ("nail kit", "kit ongles"), ("led mask", "masque led"), ("teeth whitening", "blanchiment dents")],
    "sport-fitness": [("resistance bands", "élastique musculation"), ("massage gun", "pistolet massage"), ("yoga mat", "tapis yoga"), ("knee brace", "genouillère"), ("pilates", "pilates maison")],
    "voiture": [("car cleaning", "nettoyage voiture"), ("car phone holder", "support téléphone voiture"), ("car organizer", "rangement voiture"), ("dash cam", "caméra voiture")],
    "bebe": [("baby sleep", "sommeil bébé"), ("baby carrier", "porte bébé"), ("baby bottle", "biberon"), ("toddler toy", "jouet éveil")],
    "gadgets-tech": [("phone accessories", "accessoire téléphone"), ("wireless charger", "chargeur sans fil"), ("smart gadget", "objet connecté"), ("mini projector", "mini projecteur")],
    "bureau-gaming": [("ergonomic chair", "chaise ergonomique"), ("desk organizer", "organisateur bureau"), ("gaming setup", "setup gaming"), ("standing desk", "bureau assis debout")],
    "jardin": [("garden hose", "tuyau arrosage"), ("planter", "jardinière"), ("bird feeder", "mangeoire oiseaux"), ("pool accessories", "accessoire piscine")],
    "mode-accessoires": [("women bag", "sac femme"), ("sunglasses", "lunettes de soleil"), ("watch", "montre"), ("hair accessories", "accessoire cheveux"), ("wallet", "portefeuille")],
}
# Choix Monark (à valider) : ce qui n'est pas une boutique de produits pour particuliers.
PAS_ECOM = re.compile(r"\b(gym|gyms|health club|fitness club|studio|studios|clinic|dental|chiropractic|physio|insurance|realty|real estate|mortgage|loan|"
                      r"course|courses|coaching|webinar|masterclass|academy|consult|agency|corporation|corp|industrial|industries|abrasives?|wholesale|b2b|"
                      r"supply co|manufacturing|contractor|plumbing|hvac|roofing|dealership|church|university|school|hospital)\b", re.I)
RARES_PAR_NICHE = 15  # boutiques US par niche dont le produit est cherché en Europe (le reste garde son classement normal)
# Pays lus en plus des États-Unis : Amérique, Europe, Asie (pays où les pubs sont surtout en anglais pour l'Asie).
TOUS_PAYS = ["CA", "FR", "GB", "DE", "ES", "IT", "SG", "PH", "MY"]
# 13/12 : Meta bloque après ~300 pages d'affilée. Chaque nuit : US + 3 pays à tour de rôle (tout est couvert en 3 nuits).
_tour = (int(time.time() // 86400)) % 3
PAYS_SCAN = TOUS_PAYS[_tour * 3:_tour * 3 + 3]
ETAT = {"vides": 0, "pause": False, "bloque": False, "pages": 0}


async def lire(url, brut):
    """Lecture d'une page de la bibliothèque avec pauses ; si Meta renvoie des pages vides à la suite, pause 10 min puis arrêt propre."""
    if ETAT["bloque"]: return
    avant = len(brut)
    await moteur.lire_page(url, brut)
    ETAT["pages"] += 1
    await asyncio.sleep(random.uniform(1.5, 3.5))
    if len(brut) > avant: ETAT["vides"] = 0; return
    ETAT["vides"] += 1
    if ETAT["vides"] >= 12:
        if not ETAT["pause"]:
            print(f"Meta : {ETAT['vides']} pages vides de suite après {ETAT['pages']} pages, pause 10 min", flush=True)
            ETAT["pause"], ETAT["vides"] = True, 0
            await asyncio.sleep(600)
        else:
            print(f"Meta bloque toujours après {ETAT['pages']} pages : arrêt des lectures pour cette nuit", flush=True)
            ETAT["bloque"] = True
MOTS_TRAD = {}
JOURS_MIN = 30           # choix Monark (à valider) : une pub qui tourne depuis 30 jours ou plus
PAR_NICHE = 12           # produits gardés par niche
EUROPE = ["FR", "DE", "ES", "IT"]
VIDES = set("products product new best sale official shop buy now the and for with of to in on by pro max plus".split())

URL, CLE = os.environ.get("SERVEUR_URL", "").rstrip("/"), os.environ.get("SERVEUR_CLE", "")
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}


def slug_de(lien):
    m = re.search(r"/products/([^/?#]+)", urlparse(lien or "").path)
    return m.group(1).lower() if m else None


def creative(a):
    """Une pub pour la galerie « Ses créatives » : visuel, texte complet, titre, durée, produit."""
    return {"image": a.get("image"), "video": bool(a.get("video")), "texte": (a.get("texte") or "")[:600], "titre": (a.get("titre") or "")[:120],
            "jours": a.get("jours") or 0, "debut": a.get("debut"), "versions": a.get("versions") or 1, "bouton": a.get("bouton"),
            "lien": a.get("lien"), "lienMeta": a.get("lienMeta"), "id": a.get("id"), "videoUrl": a.get("videoUrl")}


def garder_pubs(liste, nouvelle):
    """Jusqu'à 6 pubs différentes (une par visuel), les plus anciennes d'abord."""
    if not nouvelle.get("image") or any(x["lienMeta"] == nouvelle.get("lienMeta") for x in liste): return liste
    liste.append(creative(nouvelle)); liste.sort(key=lambda x: -x["jours"]); return liste[:6]


def titre_pub(a):
    """Titre de la pub ; les pubs catalogue ({{product.name}}) prennent le nom de la fiche produit."""
    # Nom de la fiche produit d'abord (le titre de la pub est souvent un slogan : « My Shower Was a Dribble! »).
    t = nom_slug(slug_de(a.get("lien")) or "").title()
    if not t.strip():
        t = "" if "{{" in (a.get("titre") or "") else (a.get("titre") or "")
    return t[:120] or None


def nom_slug(slug):
    mots = [w for w in re.split(r"[^a-z]+", slug or "") if len(w) > 2 and w not in VIDES]
    return " ".join(mots[:6])


async def lire_niche(niche, mots, pays="US"):
    """Pubs US actives sur les mots de la niche (images et vidéos), gardées si elles tournent depuis JOURS_MIN jours."""
    brut = {}
    urls = []
    for m in mots:
        base = f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={pays}&q={quote(m)}&search_type=keyword_unordered"
        urls += [base + "&media_type=all", base + "&media_type=video"]
    sem = asyncio.Semaphore(2)
    async def une(u):
        async with sem: await lire(u, brut)
    await asyncio.gather(*(une(u) for u in urls))
    pubs = [moteur.propre(a) for a in brut.values()]
    groupes = {}
    for a in pubs:
        site, slug = moteur.site_de(a), slug_de(a.get("lien"))
        if not site or not slug or (a["jours"] or 0) < JOURS_MIN: continue
        g = groupes.setdefault(site + "|" + slug, {"cle": site + "|" + slug, "niche": niche, "site": site, "slug": slug,
                                                   "url": f"https://{site}/products/{slug}", "pubs": []})
        g["pubs"].append(a)
    # Boutiques (pour Concurrents) : toute boutique dont une pub sur ces mots tourne depuis JOURS_MIN jours, produit de sa plus vieille pub.
    bout = {}
    for a in pubs:
        site = moteur.site_de(a)
        # Vraie boutique en ligne : la pub mène à une fiche produit (/products/), pas à une salle de sport, un formulaire ou WhatsApp.
        if not site or not slug_de(a.get("lien")) or (a["jours"] or 0) < JOURS_MIN or re.search(r"whatsapp|^lp\.|^go\.|^try\.", site): continue
        # Pas une boutique e-commerce de niche : services, salles de sport, pros, industrie, formations.
        if PAS_ECOM.search(" ".join(str(x or "") for x in (site, a.get("page"), a.get("titre"), a.get("lien")))): continue
        b = bout.setdefault(site, {"origine": "https://" + site, "niche": ANNUAIRE[niche], "pays": pays, "page": a["page"], "jours": 0, "nbPubs": 0})
        b["nbPubs"] += 1
        b["pubs"] = garder_pubs(b.get("pubs", []), a)
        if (a["jours"] or 0) > b["jours"]:
            b.update({"jours": a["jours"], "page": a["page"] or b["page"], "nom": nom_slug(slug_de(a["lien"])), "produit": {"titre": titre_pub(a), "image": a["image"], "url": a["lien"], "lienMeta": a["lienMeta"]}})
    out = []
    for g in groupes.values():
        l = sorted(g.pop("pubs"), key=lambda a: -(a["jours"] or 0))
        a0 = l[0]
        g.update({"page": a0["page"], "titrePub": titre_pub(a0), "texte": (a0["texte"] or "")[:300], "image": a0["image"], "video": any(a["video"] for a in l),
                  "jours": a0["jours"], "debut": a0["debut"], "nbPubs": len(l), "versions": max(a["versions"] for a in l),
                  "lienMeta": a0["lienMeta"], "videoUrl": a0.get("videoUrl"), "nom": nom_slug(g["slug"])})
        # Classement (choix Monark, à valider) : ancienneté de la plus vieille pub, puis nombre de pubs et de versions.
        g["score"] = round(g["jours"] * (1 + min(g["nbPubs"], 6) / 6) * (1 + min(g["versions"], 6) / 12))
        if g["image"] and g["nom"]: out.append(g)
    out.sort(key=lambda g: -g["score"])
    parSite, garde = {}, []
    for g in out:                      # 2 produits au plus par boutique (variété)
        parSite[g["site"]] = parSite.get(g["site"], 0) + 1
        if parSite[g["site"]] <= 2: garde.append(g)
    return garde[:PAR_NICHE], len(pubs), list(bout.values())


def traduire(noms):
    """Nom du produit en français, allemand, espagnol et italien : modèles de traduction gratuits Opus-MT (Helsinki-NLP, licence CC BY 4.0),
    calculés sur la machine du robot (aucun service payant, aucun quota)."""
    from transformers import MarianMTModel, MarianTokenizer
    out = {n: {} for n in noms}
    if not noms: return out
    for code in ["fr", "de", "es", "it"]:
        nom_m = f"Helsinki-NLP/opus-mt-en-{code}"
        tok, mod = MarianTokenizer.from_pretrained(nom_m), MarianMTModel.from_pretrained(nom_m).eval()
        for k in range(0, len(noms), 32):
            lot = noms[k:k + 32]
            enc = tok(lot, return_tensors="pt", padding=True, truncation=True, max_length=32)
            gen = mod.generate(**enc, max_new_tokens=24, num_beams=2)
            for n, t in zip(lot, tok.batch_decode(gen, skip_special_tokens=True)):
                out[n][code] = re.sub(r"[^\w\s-]", " ", t).strip().lower()
    return out


async def en_europe(p, trad, vref):
    """Pubs actives en FR, DE, ES, IT sur le même produit : nom traduit dans la pub ET photo très proche (CLIP)."""
    res, sem = {}, asyncio.Semaphore(2)
    async def pays(code):
        q = (trad.get(code.lower()) or p["nom"]).strip()
        brut = {}
        async with sem:
            await lire(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={code}&q={quote(q)}&media_type=all&search_type=keyword_unordered", brut)
        racs = [r for r in (moteur.racines(q), moteur.racines(p["nom"])) if r]
        l = [moteur.propre(a) for a in brut.values()]
        l = [a for a in l if moteur.pertinente(a, racs) and a.get("image")][:12]
        meme = 0
        if l and vref is not None:
            imgs = await asyncio.gather(*(moteur.charger_image(a["image"]) for a in l))
            ok = [x for x in imgs if x is not None]
            if ok:
                sims = moteur.empreintes(ok) @ vref
                meme = int((sims >= 0.86).sum())
        res[code] = {"lues": len(brut), "surLeNom": len(l), "memeProduit": meme}
    await asyncio.gather(*(pays(c) for c in EUROPE))
    return res


async def annuaire(liste):
    """Pubs actives des boutiques de l'ancien annuaire (recherche de leur adresse dans la bibliothèque, tous pays)."""
    sem, out = asyncio.Semaphore(2), []
    async def une(b):
        brut = {}
        hote = urlparse(b["origine"]).hostname.removeprefix("www.")
        async with sem:
            await lire(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&q={quote(hote)}&media_type=all&search_type=keyword_unordered", brut)
        l = [a for a in (moteur.propre(x) for x in brut.values()) if (moteur.site_de(a) or "").removeprefix("www.") == hote]
        l.sort(key=lambda a: -(a["jours"] or 0))
        r = {"origine": b["origine"], "niche": b["niche"], "pays": b.get("pays") or "", "page": l[0]["page"] if l else None,
             "jours": (l[0]["jours"] or 0) if l else 0, "nbPubs": len(l), "lues": len(brut)}
        # Recherche vide ou Meta bloqué : on ne sait pas (-1), la boutique n'est PAS notée « sans pub ».
        if not brut or ETAT["bloque"]: r["nbPubs"] = -1 if not l else r["nbPubs"]
        if l: r["pubs"] = [creative(x) for x in l if x.get("image")][:6]
        if l: r["produit"] = {"titre": titre_pub(l[0]), "image": l[0]["image"], "url": l[0]["lien"], "lienMeta": l[0]["lienMeta"]}
        out.append(r)
    await asyncio.gather(*(une(b) for b in liste))
    return out


async def marquer_rares(boutiques):
    """Bonus : le produit de la pub d'une boutique US n'a aucune pub en Europe (même nom traduit + photo très proche)."""
    us = {}
    for b in boutiques:
        if b["pays"] in ("US", "CA", "SG", "PH", "MY") and b.get("nom") and b.get("produit", {}).get("image"): us.setdefault(b["niche"], []).append(b)
    choix = [b for l in us.values() for b in sorted(l, key=lambda x: -x["jours"])[:RARES_PAR_NICHE]]
    trads = traduire(sorted({b["nom"] for b in choix}))
    for b in choix:
        img = await moteur.charger_image(b["produit"]["image"])
        vref = moteur.empreintes([img])[0] if img is not None else None
        eu = await en_europe({"nom": b["nom"]}, trads.get(b["nom"]) or {}, vref)
        b["produit"]["absentEurope"] = all(v["memeProduit"] == 0 for v in eu.values())
    print(f"rares : {sum(1 for b in choix if b['produit'].get('absentEurope'))} sur {len(choix)} sans pub en Europe", flush=True)


async def remplacer(verifiees, boutiques):
    """Chaque boutique masquée (sans pub) d'une niche est remplacée par une boutique trouvée dans les pubs Meta."""
    manques = {}
    if URL and CLE and os.environ.get("ENVOYER"):
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                await c.post(URL + "/api/admin/bestus/rendre", json={"niches": [], "produits": [], "boutiques": verifiees}, headers=H)
                manques = (await c.get(URL + "/api/admin/bestus/annuaire?n=0", headers=H)).json().get("manques") or {}
        except Exception: manques = {}
    else:  # essai : manque = boutiques masquées de ce passage
        for b in verifiees:
            if b["nbPubs"] == 0: manques[b["niche"]] = manques.get(b["niche"], 0) + 1
    deja = {b["origine"] for b in boutiques} | {b["origine"] for b in verifiees}
    for niche_a, b in list(manques.items()): manques[niche_a] = b - sum(1 for x in boutiques if x["niche"] == niche_a)
    robot = {v: k for k, v in ANNUAIRE.items() if k != "sommeil"}
    plus = []
    for niche_a, manque in manques.items():
        if manque <= 0 or niche_a not in PLUS or ETAT["bloque"]: continue
        manque = min(manque, 15)  # au plus 15 remplaçantes par niche et par nuit (le reste les nuits suivantes)
        trouve = 0
        for us, fr in PLUS[niche_a]:
            if trouve >= manque: break
            for mot, pays in ((us, "US"), (fr, "FR"), (us, "GB")):
                _, _, bts = await lire_niche(robot[niche_a], [mot], pays)
                for b in bts:
                    if b["origine"] not in deja and trouve < manque:
                        deja.add(b["origine"]); plus.append(b); trouve += 1
        print(f"remplacement {niche_a:16} à remplacer {manque:3}  trouvées {trouve:3}", flush=True)
    return plus


async def main():
    niches = [n for n in (sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else NICHES) if n in NICHES]
    await moteur.demarrer()
    if os.environ.get("SEULEMENT_ANNUAIRE"):  # vérification de l'annuaire seule (toutes les 4 h, rythme lent)
        async with httpx.AsyncClient(timeout=60) as c:
            liste = (await c.get(URL + "/api/admin/bestus/annuaire?n=" + os.environ.get("ANNUAIRE_N", "120"), headers=H)).json().get("boutiques") or []
        v = await annuaire(liste)
        print(f"annuaire : {len(v)} vérifiées, {sum(1 for b in v if b['nbPubs'] > 0)} avec pubs, {sum(1 for b in v if b['nbPubs'] == 0)} sans pub, "
              f"{sum(1 for b in v if b['nbPubs'] < 0)} pas lisibles", flush=True)
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(URL + "/api/admin/bestus/rendre", json={"niches": [], "produits": [], "boutiques": v}, headers=H)
            print("envoi serveur :", r.status_code, flush=True)
        return
    t0, tout, resume = time.time(), [], {}
    boutiques = []
    # Mots des niches traduits en allemand, espagnol, italien (Opus-MT, gratuit) pour lire les pubs de ces pays.
    noms = sorted({m for n in niches for m in NICHES[n][:2]})
    tr = traduire(noms)
    for pays, code in (("DE", "de"), ("ES", "es"), ("IT", "it")):
        MOTS_TRAD[pays] = {n: [tr.get(m, {}).get(code) or m for m in NICHES[n][:2]] for n in niches}
    for n in niches:
        prods, lues, bts = await lire_niche(n, NICHES[n], "US")
        vus, parpays = {b["origine"] for b in bts}, {"US": len(bts)}
        for pays in PAYS_SCAN:
            mots = NICHES_FR.get(n) if pays == "FR" else (MOTS_TRAD.get(pays, {}).get(n) if pays in MOTS_TRAD else NICHES[n][:2])
            if not mots: continue
            _, l2, b2 = await lire_niche(n, mots, pays)
            b2 = [b for b in b2 if b["origine"] not in vus]; vus |= {b["origine"] for b in b2}
            lues += l2; bts += b2; parpays[pays] = len(b2)
        resume[n] = {"pubsLues": lues, "produits": len(prods), "boutiques": len(bts), "parPays": parpays}
        tout += prods; boutiques += bts
        print(f"{n:10} pubs lues {lues:5}  produits {len(prods):3}  boutiques {len(bts):3} {parpays}", flush=True)
    # Ancien annuaire : 200 boutiques par nuit, les moins récemment vérifiées d'abord (liste donnée par le serveur).
    liste = []
    if URL and CLE and os.environ.get("ENVOYER"):
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                liste = (await c.get(URL + "/api/admin/bestus/annuaire?n=" + os.environ.get("ANNUAIRE_N", "200"), headers=H)).json().get("boutiques") or []
        except Exception: liste = []
    elif os.environ.get("ANNUAIRE_ESSAI") and os.path.exists(os.environ["ANNUAIRE_ESSAI"]):
        liste = json.load(open(os.environ["ANNUAIRE_ESSAI"], encoding="utf-8"))
    verifiees = await annuaire(liste) if liste else []
    print(f"annuaire : {len(verifiees)} boutiques vérifiées, {sum(1 for b in verifiees if b['nbPubs'])} avec des pubs actives", flush=True)
    boutiques += await remplacer(verifiees, boutiques)
    await marquer_rares(boutiques)
    if os.environ.get("SANS_EUROPE"):
        json.dump({"cree": int(time.time() * 1000), "niches": resume, "produits": tout, "boutiques": boutiques, "annuaire": verifiees}, open("bestus.json", "w", encoding="utf-8"), ensure_ascii=False)
        print(f"fini (sans Europe) : {len(tout)} produits, {round(time.time() - t0)} s", flush=True); return
    trads = traduire(sorted({p["nom"] for p in tout}))
    for p in tout:
        img = await moteur.charger_image(p["image"])
        vref = moteur.empreintes([img])[0] if img is not None else None
        p["europe"] = await en_europe(p, trads.get(p["nom"]) or {}, vref)
        p["absentEurope"] = all(v["memeProduit"] == 0 for v in p["europe"].values())
    json.dump({"cree": int(time.time() * 1000), "niches": resume, "produits": tout, "boutiques": boutiques, "annuaire": verifiees, "temps": round(time.time() - t0)}, open("bestus.json", "w", encoding="utf-8"), ensure_ascii=False)
    print(f"fini : {len(tout)} produits, {sum(p['absentEurope'] for p in tout)} sans pub en Europe, {round(time.time() - t0)} s", flush=True)
    if URL and CLE and os.environ.get("ENVOYER"):
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(URL + "/api/admin/bestus/rendre", json={"niches": list(resume), "produits": tout, "boutiques": boutiques + verifiees}, headers=H)
            print("envoi serveur :", r.status_code, flush=True)

if __name__ == "__main__":
    asyncio.run(main())
