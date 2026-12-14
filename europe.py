"""14/12/2026 — Fenêtre Europe (Monark). Pour chaque best-seller US : est-il déjà poussé en pub en France, Allemagne,
Espagne, Italie ? Nom traduit dans chaque langue + photo très proche (CLIP), boutiques européennes distinctes.
Robot séparé de bestus.py : Meta bloque après ~230 pages, la vérification Europe faite en fin de passage ne lisait rien.
Ici, ~45 produits par passage (4 pages chacun, ~180 pages), les moins récemment vérifiés d'abord."""
import asyncio, os, time
import httpx
import moteur
import bestus
from bestus import en_europe, traduire, URL, CLE, H, ETAT


async def main():
    n = int(os.environ.get("EUROPE_N") or 45)
    async with httpx.AsyncClient(timeout=60) as c:
        prods = (await c.get(URL + f"/api/admin/bestus/europe-liste?n={n}", headers=H)).json().get("produits") or []
    print("produits à vérifier :", len(prods), flush=True)
    if not prods: return
    await moteur.demarrer()
    trads = traduire(sorted({p["nom"] for p in prods if p.get("nom")}))
    t0, faits = time.time(), []
    for i, p in enumerate(prods):
        if ETAT["bloque"]: print("Meta bloque : arrêt, reprise au prochain passage", flush=True); break
        img = await moteur.charger_image(p.get("image") or "")
        vref = moteur.empreintes([img])[0] if img is not None else None
        eu = await en_europe(p, trads.get(p["nom"]) or {}, vref)
        nb = len({h for v in eu.values() for h in v.get("boutiques", [])})
        faits.append({"cle": p["cle"], "nomFr": (trads.get(p["nom"]) or {}).get("fr"), "pays": eu})
        print(f"{i + 1}/{len(prods)} {p['nom'][:40]:40} lues {sum(v['lues'] for v in eu.values()):3}  même produit {sum(v['memeProduit'] for v in eu.values()):2}  boutiques {nb}", flush=True)
        if len(faits) >= 15:   # envoi au fil de l'eau : rien n'est perdu si Meta bloque ensuite
            async with httpx.AsyncClient(timeout=60) as c:
                print("envoi :", (await c.post(URL + "/api/admin/bestus/europe", headers=H, json={"liste": faits})).text[:120], flush=True)
            faits = []
    if faits:
        async with httpx.AsyncClient(timeout=60) as c:
            print("envoi :", (await c.post(URL + "/api/admin/bestus/europe", headers=H, json={"liste": faits})).text[:120], flush=True)
    print(f"fini en {round(time.time() - t0)} s, {ETAT['pages']} pages lues", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
