"""14/12/2026 (Amine : « il y a encore des produits basiques ») — même juge sévère que tri.py, appliqué aux PRODUITS
best-sellers (Produits gagnants : Fenêtre Europe et Best-sellers). Vraie photo + titre lus sur la page produit de la boutique,
photo de la pub en secours. APPLIQUER=1 pour envoyer le verdict au serveur, sinon simple rapport."""
import asyncio, json, os, re
import httpx
import moteur
import tri
from photos import lire as lire_fiche
from bestus import URL, H

# Produits de tous les jours en plus (vus le 14/12 dans la Fenêtre Europe : carnet, pommade, lot de vêtements, collier).
tri.BANAL += ["a notebook", "a paper journal", "a jar of cream", "a tube of ointment", "a bottle of lotion", "a simple necklace",
              "a pair of earrings", "a bracelet", "a ring", "a pile of clothes", "a pair of leggings", "a swimsuit", "a bra", "a dress on a model"]
MOTS_BASIQUES = re.compile(r"\b(journals?|notebooks?|planners?|ointment|creams?|balm|lotions?|serum|necklaces?|earrings?|bracelets?|rings?|pendant|"
                           r"bundle|pieces|dress(es)?|leggings|bras?|underwear|panties|swimsuits?|bikini|shirts?|pants|shorts|jackets?|sweaters?|"
                           r"bedsheets?|sheets?|perfume|fragrance|soap|shampoo|vitamins?|supplements?|gummies|tea|coffee)\b", re.I)


async def juger(c, p, sem):
    f = await lire_fiche(c, {"cle": p["cle"], "url": p["url"]}, sem) if p.get("url") and "/products/" in p["url"] else {}
    photo, titre = f.get("photo") or p.get("image"), f.get("titre") or p.get("titre") or ""
    im = await moteur.charger_image(photo) if photo else None
    if im is None: return {**p, "fiche": f, "note": None, "retire": False, "raison": "photo illisible"}
    bn = round(tri.banal(moteur.empreintes([im])[0], titre), 3)
    utile = bool(tri.MOTS_UTILES.search(titre)) and not tri.MOTS_BANALS.search(titre)
    mots = tri.MOTS_BANALS.search(titre) or MOTS_BASIQUES.search(titre)
    if utile: retire, raison = False, "résout un problème"
    elif mots: retire, raison = True, f"produit basique ({mots.group(0).lower()})"
    elif bn > tri.BANAL_SEUIL: retire, raison = True, "photo de produit de tous les jours"
    else: retire, raison = False, "produit de niche"
    return {**p, "titre": titre, "fiche": f, "note": bn, "retire": retire, "raison": raison}


async def main():
    if os.environ.get("ESSAI_FICHIER"): prods = json.load(open(os.environ["ESSAI_FICHIER"], encoding="utf-8"))
    else:
        async with httpx.AsyncClient(timeout=60) as c: prods = (await c.get(URL + "/api/admin/bestus/tri-produits-liste", headers=H)).json().get("produits") or []
    print("produits à juger :", len(prods), flush=True)
    sem = asyncio.Semaphore(2)
    async with httpx.AsyncClient(timeout=60) as c:
        res = await asyncio.gather(*(juger(c, p, sem) for p in prods))
    gardes, sortis = [r for r in res if not r["retire"]], [r for r in res if r["retire"]]
    print(f"\nGARDÉS {len(gardes)}   ÉCARTÉS {len(sortis)}", flush=True)
    for r in sorted(res, key=lambda r: (r["retire"], r["niche"])):
        print(f"{'ÉCARTÉ' if r['retire'] else 'gardé '} | {r['niche']:9} | {str(r['note']):6} | {r['titre'][:60]:60} | {r['raison']}", flush=True)
    json.dump(res, open("tri_produits.json", "w", encoding="utf-8"), ensure_ascii=False)
    if os.environ.get("APPLIQUER") == "1":
        async with httpx.AsyncClient(timeout=60) as c:
            print("envoi :", (await c.post(URL + "/api/admin/bestus/tri-produits", headers=H, json={"liste": [{"cle": r["cle"], "retire": r["retire"], "raison": r["raison"]} for r in res if r["note"] is not None]})).text[:120], flush=True)
            fiches = [{"cle": r["cle"], **{k: r["fiche"].get(k) for k in ("photo", "titre", "prix")}} for r in res if r["fiche"].get("photo")]
            print("photos :", (await c.post(URL + "/api/admin/bestus/photos", headers=H, json={"liste": fiches})).text[:120], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
