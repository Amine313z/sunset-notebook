"""14/12/2026 (Amine : « range-les ») — boutiques actives de Concurrents rangées dans la mauvaise niche (mascara dans Bébé,
litière pour chat dans Bébé, aspirateur dans Voiture...). Une boutique change de niche seulement si la photo de son produit
(CLIP) ET un mot de son nom désignent la même autre niche, et qu'aucun mot du nom ne colle à sa niche actuelle.
APPLIQUER=1 pour déplacer, sinon simple rapport."""
import asyncio, os
import httpx
import moteur
import tri
from bestus import scores_niches, ANNUAIRE, URL, H


async def juger(b, sem):
    prods = await tri.produits_de(b, sem)
    if not prods: return None
    im = await moteur.charger_image(prods[0][0])
    if im is None: return None
    titre = prods[0][1] or ""
    best = scores_niches(moteur.empreintes([im])[0], titre)
    top = max(best, key=best.get)
    vers = ANNUAIRE.get(top)
    if not vers or vers == b["niche"]: return None
    if tri.mot_de_niche(titre, b["niche"]) or not tri.mot_de_niche(titre, vers): return None
    return {"origine": b["origine"], "de": b["niche"], "vers": vers, "titre": titre}


async def main():
    async with httpx.AsyncClient(timeout=60) as c:
        bts = (await c.get(URL + "/api/admin/bestus/actives-liste", headers=H)).json().get("boutiques") or []
    print("boutiques actives :", len(bts), flush=True)
    sem = asyncio.Semaphore(4)
    res = [r for r in await asyncio.gather(*(juger(b, sem) for b in bts)) if r]
    print(f"\nA RANGER {len(res)}", flush=True)
    for r in sorted(res, key=lambda r: (r["de"], r["vers"])):
        print(f"{r['de']:16} -> {r['vers']:16} | {r['titre'][:60]:60} | {r['origine'][8:45]}", flush=True)
    if os.environ.get("APPLIQUER") == "1" and res:
        async with httpx.AsyncClient(timeout=60) as c:
            print("envoi :", (await c.post(URL + "/api/admin/bestus/ranger", headers=H, json={"liste": res})).text[:120], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
