"""Produits gagnants tirés des boutiques concurrentes déjà connues (15/12/2026, Amine : « faut vraiment que ça augmente »).
Les pubs Meta de ces boutiques sont déjà en base (relevés précédents) : aucune nouvelle lecture de Meta ici.
Pour chaque boutique : son produit dont la pub tourne depuis le plus longtemps, puis les mêmes règles que bestus.py
(niche vérifiée sur la photo, même produit chez plusieurs boutiques, ancienneté, nombre de pubs, tri des produits ensuite).
"""
import asyncio, json, os, re, time
from urllib.parse import urlparse
import httpx
import moteur
import bestus as B

RECENTS = set()
INVERSE = {v: k for k, v in B.ANNUAIRE.items() if k != "sommeil"}   # « sommeil » partage l'annuaire « maison »


def produits_de(bt, deja):
    hote = urlparse(bt["origine"]).netloc.removeprefix("www.")
    n = INVERSE.get(bt.get("niche"))
    if not n or not hote: return None, []
    pubs = [a for a in (bt.get("pubs") or []) if B.slug_de(a.get("lien")) and a.get("image")]
    texte = " ".join(str(x or "") for x in (hote, bt.get("page")) + tuple(a.get("titre") for a in pubs[:2]))
    if not pubs or B.PAS_ECOM.search(texte) or re.search(r"whatsapp|^lp\.|^go\.|^try\.", hote): return n, []
    groupes = {}
    for a in pubs: groupes.setdefault(B.slug_de(a["lien"]), []).append(a)
    principal = max(groupes, key=lambda k: max(a.get("jours") or 0 for a in groupes[k]))   # produit de sa plus vieille pub
    out = []
    for slug, l in groupes.items():
        l.sort(key=lambda a: -(a.get("jours") or 0))
        a0 = l[0]
        cle = hote + "|" + slug
        if (a0.get("jours") or 0) < B.JOURS_TENDANCE or cle in deja or ("www." + cle) in deja: continue
        nb = max(len(l), bt.get("nb_pubs") or 0) if slug == principal else len(l)   # produit principal : les pubs actives de la boutique (la base n'en garde que 6)
        g = {"cle": cle, "niche": n, "site": hote, "slug": slug, "url": f"https://{hote}/products/{slug}", "pays": bt.get("pays") or "US",
             "page": bt.get("page") or a0.get("page"), "titrePub": B.titre_pub(a0), "texte": (a0.get("texte") or "")[:300], "image": a0["image"],
             "video": any(a.get("video") for a in l), "jours": a0.get("jours") or 0, "debut": a0.get("debut"), "nbPubs": nb,
             "versions": max(a.get("versions") or 1 for a in l), "lienMeta": a0.get("lienMeta"), "videoUrl": a0.get("videoUrl"), "nom": B.nom_slug(slug)}
        g["score"] = round(g["jours"] * (1 + min(nb, 6) / 6) * (1 + min(g["versions"], 6) / 12))
        if g["nom"]: out.append(g)
    return n, out


async def main():
    H, URL = B.H, B.URL
    async with httpx.AsyncClient(timeout=120) as c:
        d = (await c.get(URL + "/api/admin/bestus/source-boutiques?n=3000", headers=H)).json()
    deja = set(d.get("deja") or [])
    RECENTS.update(urlparse(b["origine"]).netloc.removeprefix("www.") for b in d.get("boutiques") or [] if (b.get("maj") or 0) > (time.time() - 3 * 86400) * 1000)
    print("boutiques relues depuis moins de 3 jours :", len(RECENTS), flush=True)
    par_niche, cache = {}, {}
    for bt in d.get("boutiques") or []:
        n, prods = produits_de(bt, deja)
        if not prods: continue
        hote = urlparse(bt["origine"]).netloc.removeprefix("www.")
        # Pubs de la boutique déjà connues : finaliser() ne relit pas Meta (boutique « vérifiée » depuis la base).
        cache[hote] = [{"lien": a.get("lien"), "jours": a.get("jours") or 0, "versions": a.get("versions") or 1} for a in bt["pubs"]]
        par_niche.setdefault(n, []).extend(prods)
    print({n: len(l) for n, l in par_niche.items()}, flush=True)
    await moteur.demarrer()
    tout = []
    for n, prods in par_niche.items():
        uniq = {}
        for g in prods:
            if g["cle"] not in uniq or g["score"] > uniq[g["cle"]]["score"]: uniq[g["cle"]] = g
        fin, st = await B.finaliser(n, list(uniq.values()), cache)
        # 15/12/2026 (Amine, sources vérifiées) : une pub qui tourne sans coupure depuis 60 jours ou plus est un signe de rentabilité,
        # même avec 1 ou 2 pubs connues. Garde-fous : boutique relue il y a moins de 3 jours (pub encore active, sinon le produit
        # n'est plus renvoyé et sort de la liste au bout de 7 jours) et même tri de niche que les autres produits.
        pris = {p["cle"] for p in fin}
        longs = [g for g in uniq.values() if g["cle"] not in pris and (g["jours"] or 0) >= 60 and g["site"] in RECENTS]
        mp, jm, pn = B.MIN_PUBS, B.JOURS_MIN, B.PAR_NICHE
        B.MIN_PUBS, B.JOURS_MIN, B.PAR_NICHE = 1, 60, 40
        try: fin2, st2 = await B.finaliser(n, longs, cache)
        finally: B.MIN_PUBS, B.JOURS_MIN, B.PAR_NICHE = mp, jm, pn
        fin2 = [g for g in fin2 if not g.get("demarre")]
        for g in fin2: g["preuve"] = "duree"
        fin += fin2
        for p in fin: p["europe"], p["absentEurope"] = None, None
        tout += fin
        print(f"{n:10} {st} + 60 jours : {len(fin2)}", flush=True)
    print(f"fini : {len(tout)} nouveaux produits", flush=True)
    json.dump(tout, open("depuis_boutiques.json", "w", encoding="utf-8"), ensure_ascii=False)
    if os.environ.get("ENVOYER") and tout:
        async with httpx.AsyncClient(timeout=120) as c:
            for i in range(0, len(tout), 300):
                r = await c.post(URL + "/api/admin/bestus/rendre", json={"niches": [], "produits": tout[i:i + 300], "boutiques": []}, headers=H)
                print("envoi serveur :", r.status_code, r.text[:120], flush=True)
            try: print("fournisseurs à préparer :", (await c.post(URL + "/api/admin/fourn/preparer", json={}, headers=H)).json().get("ajoutes"), flush=True)
            except Exception as e: print("préparation fournisseurs :", type(e).__name__, flush=True)

if __name__ == "__main__":
    try: asyncio.run(main())
    except RuntimeError as e:
        if "Event loop is closed" not in str(e): raise
