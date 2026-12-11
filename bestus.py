"""Best-sellers des États-Unis : pubs Meta actives depuis longtemps, par niche, et présence du même produit en Europe.
Lecture de la bibliothèque publique de pubs (même méthode que moteur.py). Rien n'est acheté, aucune connexion.
Utilisation : python bestus.py [niches séparées par des virgules] -> bestus.json (ENVOYER=1 : envoi au serveur Monark)
"""
import asyncio, json, os, re, sys, time
from urllib.parse import quote, urlparse

import httpx, numpy as np
import moteur

# Mots de recherche US par niche (anglais). Choix Monark (à valider) : larges, pour ramener des produits variés.
NICHES = {
    "maison": ["home gadget", "home organization", "led lamp", "cleaning tool"],
    "cuisine": ["kitchen gadget", "kitchen tool"],
    "animaux": ["dog accessories", "cat toy", "pet grooming"],
    "beaute": ["face massager", "hair tool", "beauty device"],
    "sport": ["home workout", "fitness equipment", "posture"],
    "voiture": ["car accessories", "car gadget"],
    "bebe": ["baby essentials", "baby gadget"],
    "gadgets": ["useful gadget", "tech gadget"],
    "bureau": ["desk accessories", "gaming accessories"],
    "jardin": ["garden tool", "outdoor solar light"],
    "sommeil": ["sleep pillow", "neck pillow", "sleep better"],
}
JOURS_MIN = 30           # choix Monark (à valider) : une pub qui tourne depuis 30 jours ou plus
PAR_NICHE = 12           # produits gardés par niche
EUROPE = ["FR", "DE", "ES", "IT"]
VIDES = set("products product new best sale official shop buy now the and for with of to in on by pro max plus".split())

URL, CLE = os.environ.get("SERVEUR_URL", "").rstrip("/"), os.environ.get("SERVEUR_CLE", "")
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}


def slug_de(lien):
    m = re.search(r"/products/([^/?#]+)", urlparse(lien or "").path)
    return m.group(1).lower() if m else None


def nom_slug(slug):
    mots = [w for w in re.split(r"[^a-z]+", slug or "") if len(w) > 2 and w not in VIDES]
    return " ".join(mots[:6])


async def lire_niche(niche, mots):
    """Pubs US actives sur les mots de la niche (images et vidéos), gardées si elles tournent depuis JOURS_MIN jours."""
    brut = {}
    urls = []
    for m in mots:
        base = f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=US&q={quote(m)}&search_type=keyword_unordered"
        urls += [base + "&media_type=all", base + "&media_type=video"]
    sem = asyncio.Semaphore(3)
    async def une(u):
        async with sem: await moteur.lire_page(u, brut)
    await asyncio.gather(*(une(u) for u in urls))
    pubs = [moteur.propre(a) for a in brut.values()]
    groupes = {}
    for a in pubs:
        site, slug = moteur.site_de(a), slug_de(a.get("lien"))
        if not site or not slug or (a["jours"] or 0) < JOURS_MIN: continue
        g = groupes.setdefault(site + "|" + slug, {"cle": site + "|" + slug, "niche": niche, "site": site, "slug": slug,
                                                   "url": f"https://{site}/products/{slug}", "pubs": []})
        g["pubs"].append(a)
    out = []
    for g in groupes.values():
        l = sorted(g.pop("pubs"), key=lambda a: -(a["jours"] or 0))
        a0 = l[0]
        g.update({"page": a0["page"], "titrePub": a0["titre"], "texte": (a0["texte"] or "")[:300], "image": a0["image"], "video": any(a["video"] for a in l),
                  "jours": a0["jours"], "debut": a0["debut"], "nbPubs": len(l), "versions": max(a["versions"] for a in l),
                  "lienMeta": a0["lienMeta"], "nom": nom_slug(g["slug"])})
        # Classement (choix Monark, à valider) : ancienneté de la plus vieille pub, puis nombre de pubs et de versions.
        g["score"] = round(g["jours"] * (1 + min(g["nbPubs"], 6) / 6) * (1 + min(g["versions"], 6) / 12))
        if g["image"] and g["nom"]: out.append(g)
    out.sort(key=lambda g: -g["score"])
    parSite, garde = {}, []
    for g in out:                      # 2 produits au plus par boutique (variété)
        parSite[g["site"]] = parSite.get(g["site"], 0) + 1
        if parSite[g["site"]] <= 2: garde.append(g)
    return garde[:PAR_NICHE], len(pubs)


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
    res, sem = {}, asyncio.Semaphore(3)
    async def pays(code):
        q = (trad.get(code.lower()) or p["nom"]).strip()
        brut = {}
        async with sem:
            await moteur.lire_page(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={code}&q={quote(q)}&media_type=all&search_type=keyword_unordered", brut)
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


async def main():
    niches = [n for n in (sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else NICHES) if n in NICHES]
    await moteur.demarrer()
    t0, tout, resume = time.time(), [], {}
    for n in niches:
        prods, lues = await lire_niche(n, NICHES[n])
        resume[n] = {"pubsLues": lues, "produits": len(prods)}
        tout += prods
        print(f"{n:10} pubs lues {lues:4}  produits gardés {len(prods)}", flush=True)
    if os.environ.get("SANS_EUROPE"):
        json.dump({"cree": int(time.time() * 1000), "niches": resume, "produits": tout}, open("bestus.json", "w", encoding="utf-8"), ensure_ascii=False)
        print(f"fini (sans Europe) : {len(tout)} produits, {round(time.time() - t0)} s", flush=True); return
    trads = traduire(sorted({p["nom"] for p in tout}))
    for p in tout:
        img = await moteur.charger_image(p["image"])
        vref = moteur.empreintes([img])[0] if img is not None else None
        p["europe"] = await en_europe(p, trads.get(p["nom"]) or {}, vref)
        p["absentEurope"] = all(v["memeProduit"] == 0 for v in p["europe"].values())
    json.dump({"cree": int(time.time() * 1000), "niches": resume, "produits": tout, "temps": round(time.time() - t0)}, open("bestus.json", "w", encoding="utf-8"), ensure_ascii=False)
    print(f"fini : {len(tout)} produits, {sum(p['absentEurope'] for p in tout)} sans pub en Europe, {round(time.time() - t0)} s", flush=True)
    if URL and CLE and os.environ.get("ENVOYER"):
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(URL + "/api/admin/bestus/rendre", json={"niches": list(resume), "produits": tout}, headers=H)
            print("envoi serveur :", r.status_code, flush=True)

if __name__ == "__main__":
    asyncio.run(main())
