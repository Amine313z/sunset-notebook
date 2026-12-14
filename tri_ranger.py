"""14/12/2026 (Amine : « range-les ») — boutiques actives de Concurrents rangées dans la mauvaise niche (mascara dans Bébé,
litière pour chat dans Bébé, aspirateur dans Voiture...). Une boutique change de niche seulement si la photo de son produit
(CLIP) ET un mot de son nom désignent la même autre niche, et qu'aucun mot du nom ne colle à sa niche actuelle.
APPLIQUER=1 pour déplacer, sinon simple rapport."""
import asyncio, os
import httpx
import moteur
import tri
from bestus import scores_niches, ANNUAIRE, URL, H

# Contrôle du 14/12 : déplacements faux vus dans l'essai (brosse de jante, tapis de marche, sac à langer, plumeau voiture, draisienne).
NE_PAS_BOUGER = {"https://vikingcarcare.com", "https://kuipers-fitness.de", "https://blondeetbruneenlayette.com", "https://cozyhoome.com", "https://guardianbikes.com"}
tri.MOTS["beaute-outils"] += ["mascara", "lipstick", "eyeliner", "brow", "cils", "épilat", "epilat", "shaver", "rasoir", "teeth", "dents"]
tri.MOTS["animaux"] += ["litter", "litière", "meow", "paw", "patte", "chien", "chat", "kitty", "puppy"]


async def juger(b, sem):
    prods = await tri.produits_de(b, sem)
    if not prods: return None
    im = await moteur.charger_image(prods[0][0])
    if im is None: return None
    titre = prods[0][1] or ""
    if b["origine"] in NE_PAS_BOUGER or tri.mot_de_niche(titre, b["niche"]): return None
    best = scores_niches(moteur.empreintes([im])[0], titre)
    vers = ANNUAIRE.get(max(best, key=best.get))
    # 1) photo et mot du nom d'accord sur une autre niche ; 2) sinon, un seul autre jeu de mots du nom colle (litière -> animaux).
    if not (vers and vers != b["niche"] and tri.mot_de_niche(titre, vers)):
        autres = {n for n in set(ANNUAIRE.values()) if n != b["niche"] and tri.mot_de_niche(titre, n)}
        vers = autres.pop() if len(autres) == 1 else None
    return {"origine": b["origine"], "de": b["niche"], "vers": vers, "titre": titre} if vers else None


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
