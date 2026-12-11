"""Robot résident : prend les demandes en attente, les traite, renvoie le résultat. Tourne ~5 h 45."""
import asyncio, os, time, traceback
import httpx
import moteur

URL, CLE = os.environ["SERVEUR_URL"].rstrip("/"), os.environ["SERVEUR_CLE"]
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}
FIN = time.time() + float(os.environ.get("DUREE_MIN", "345")) * 60


async def traiter(c, dem):
    try:
        res = await moteur.pubs(moteur.Demande(dem.get("q"), dem.get("pays"), dem.get("image"), dem.get("concurrents"), dem.get("variantes")))
        corps = {"id": dem["id"], "resultat": res}
    except Exception as e:
        print("erreur :", type(e).__name__, flush=True); corps = {"id": dem["id"], "erreur": str(e)[:300]}
    for _ in range(3):
        try:
            r = await c.post(URL + "/api/admin/pubs/rendre", json=corps, headers=H)
            if r.status_code < 500: break
        except Exception:
            await asyncio.sleep(2)
    # Journal public (dépôt public) : ni le produit ni l'adresse, seulement la durée.
    print(time.strftime("%H:%M:%S"), "ok" if "resultat" in corps else "erreur", f"{corps['resultat']['temps']['total']} s" if "resultat" in corps else "", flush=True)


async def main():
    await moteur.demarrer()
    taches = set()
    async with httpx.AsyncClient(timeout=20) as c:
        while time.time() < FIN:
            try:
                if len(taches) < 3:
                    r = await c.get(URL + "/api/admin/pubs/prendre", headers=H)
                    dem = r.json().get("demande") if r.status_code == 200 else None
                    if dem:
                        t = asyncio.create_task(traiter(c, dem)); taches.add(t); t.add_done_callback(taches.discard)
                        continue
            except Exception as e:
                print("prendre :", type(e).__name__, flush=True)
            await asyncio.sleep(2)
        if taches: await asyncio.wait(taches, timeout=120)

asyncio.run(main())
