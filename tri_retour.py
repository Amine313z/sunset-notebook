"""14/12/2026 (Amine : « remplis Monark ») — boutiques retirées le 13/12 pour « mauvaise niche » (pas les grandes marques ni
les produits banals) : rejugées seulement sur « produit basique ou non » (même juge sévère que tri.py) et sur la taille du catalogue.
Celles qui ont un vrai produit de niche reviennent dans leur liste. APPLIQUER=1 pour les remettre, sinon simple rapport."""
import asyncio, os
import httpx
import moteur
import tri
from bestus import URL, H


async def juger(b, sem):
    prods = await tri.produits_de(b, sem)
    if not prods: return {**b, "remettre": False, "raison": "produit illisible"}
    im = await moteur.charger_image(prods[0][0])
    if im is None: return {**b, "remettre": False, "raison": "photo illisible"}
    titre = prods[0][1] or ""
    bn = tri.banal(moteur.empreintes([im])[0], titre)
    utile = bool(tri.MOTS_UTILES.search(titre)) and not tri.MOTS_BANALS.search(titre)
    if (b.get("_catalogue") or 0) >= tri.GROS_CATALOGUE: return {**b, "titre": titre, "remettre": False, "raison": "grande marque"}
    if utile: return {**b, "titre": titre, "remettre": True, "raison": "résout un problème"}
    if tri.MOTS_BANALS.search(titre): return {**b, "titre": titre, "remettre": False, "raison": "produit basique"}
    if bn > tri.BANAL_SEUIL: return {**b, "titre": titre, "remettre": False, "raison": "photo de produit de tous les jours"}
    return {**b, "titre": titre, "remettre": True, "raison": "produit de niche"}


async def main():
    async with httpx.AsyncClient(timeout=60) as c:
        bts = (await c.get(URL + "/api/admin/bestus/hors-niche-liste", headers=H)).json().get("boutiques") or []
    print("boutiques à rejuger :", len(bts), flush=True)
    sem = asyncio.Semaphore(4)
    res = await asyncio.gather(*(juger(b, sem) for b in bts))
    oui = [r for r in res if r["remettre"]]
    print(f"\nREMISES {len(oui)}   LAISSÉES {len(res) - len(oui)}", flush=True)
    for r in sorted(res, key=lambda r: (not r["remettre"], r["niche"])):
        print(f"{'REMISE ' if r['remettre'] else 'laissée'} | {r['niche']:16} | {(r.get('titre') or '')[:55]:55} | {r['origine'][8:45]:37} | {r['raison']}", flush=True)
    if os.environ.get("APPLIQUER") == "1" and oui:
        async with httpx.AsyncClient(timeout=60) as c:
            print("envoi :", (await c.post(URL + "/api/admin/bestus/remettre", headers=H, json={"liste": [{"origine": r["origine"], "niche": r["niche"]} for r in oui]})).text[:120], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
