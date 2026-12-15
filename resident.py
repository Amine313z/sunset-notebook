"""Robot résident : prend les demandes en attente, les traite, renvoie le résultat. Tourne ~5 h 45."""
import asyncio, os, time, traceback
import httpx
import moteur, fournisseur, noms, gardien

URL, CLE = os.environ["SERVEUR_URL"].rstrip("/"), os.environ["SERVEUR_CLE"]
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}
FIN = time.time() + float(os.environ.get("DUREE_MIN", "345")) * 60


PAUSE_META = 0

# 15/12/2026 (testé) : chef d'orchestre. Chaque robot pointe chaque minute (état, version, freinage) et se met à jour seul :
# dès qu'un nouveau code est publié, il finit ses tâches en cours, s'arrête, et le 1er robot du relais relance le relais.
ROBOT = os.environ.get("ROBOT", "?")
WF = os.environ.get("GITHUB_WORKFLOW_REF", "").split("@")[0].rsplit("/", 1)[-1] or "run.yml"
ID = WF.replace(".yml", "") + "-" + ROBOT
VERSION = os.environ.get("GITHUB_SHA", "")
DEBUT = time.time()
TACHES = set()
GH = {"Authorization": "Bearer " + os.environ.get("GH_TOKEN", ""), "Accept": "application/vnd.github+json"}


async def pointer(c):
    while time.time() < FIN:
        try:
            await c.post(URL + "/api/admin/robots/pointer", headers=H, timeout=15, json={
                "id": ID, "role": "resident", "version": VERSION[:7], "run": os.environ.get("GITHUB_RUN_ID", ""),
                "debut": int(DEBUT * 1000), "freine": int(PAUSE_META * 1000), "taches": len(TACHES), "infos": {"finDans": int((FIN - time.time()) / 60)}})
        except Exception as e:
            print("pointer :", type(e).__name__, flush=True)
        await asyncio.sleep(60)


async def surveiller_version(c):
    global FIN
    repo = os.environ.get("GH_REPO", "")
    while time.time() < FIN and repo and VERSION:
        await asyncio.sleep(180)
        try:
            r = await c.get(f"https://api.github.com/repos/{repo}/commits/main", headers=GH, timeout=20)
            sha = r.json().get("sha", "") if r.status_code == 200 else ""
        except Exception:
            sha = ""
        if sha and sha != VERSION:
            print(time.strftime("%H:%M:%S"), "nouveau code", sha[:7], ": fin des tâches en cours puis relance", flush=True)
            FIN = time.time()
            if ROBOT in ("1", "3", "5"):   # un seul robot par relais relance le relais (il attend son tour derrière l'ancien)
                try:
                    await c.post(f"https://api.github.com/repos/{repo}/actions/workflows/{WF}/dispatches", json={"ref": "main"}, headers=GH, timeout=20)
                except Exception as e:
                    print("relance :", type(e).__name__, flush=True)
            return


async def traiter(c, dem):
    if dem.get("base") and dem.get("image"):
        try: corps = {"id": dem["id"], "resultat": await moteur.photo_seule(dem["base"], dem["image"])}
        except Exception as e: print("photo seule :", type(e).__name__, flush=True); corps = None
        if corps:
            for _ in range(3):
                try:
                    r = await c.post(URL + "/api/admin/pubs/rendre", json=corps, headers=H)
                    if r.status_code < 500: break
                except Exception: await asyncio.sleep(2)
            print(time.strftime("%H:%M:%S"), "photo seule", corps["resultat"]["temps"]["total"], "s", flush=True); return
    try:
        # Autres noms (faute corrigée, nom anglais, nom proche) : noms.py, gratuit et sans quota.
        var = [v for v in (dem.get("variantes") or []) if v]
        try: var = await asyncio.to_thread(noms.autres_noms, dem.get("q") or "", "FR" if (dem.get("pays") or "ALL") == "ALL" else dem.get("pays"), None, var[0] if var else None)
        except Exception as e: print("noms :", type(e).__name__, flush=True)
        var = list(dict.fromkeys(v.lower() for v in var))[:3]
        dm = moteur.Demande(dem.get("q"), dem.get("pays"), dem.get("image"), dem.get("concurrents"), var[:3])
        async def partiel(r):
            try: await c.post(URL + "/api/admin/pubs/partiel", json={"id": dem["id"], "resultat": r}, headers=H)
            except Exception: pass
        dm.partiel = partiel
        res = await moteur.pubs(dm)
        corps = {"id": dem["id"], "resultat": res}
        # 15/12/2026 : rien lu chez Meta (ce robot est freiné) : la demande repart chez un autre robot, et celui-ci fait une pause.
        if not res.get("pubsLues"):
            global PAUSE_META
            PAUSE_META = time.time() + 180; corps["rejouer"] = True   # 15/12/2026 : 3 min au lieu de 10 (test de charge : 4 robots à l'arrêt 10 min en même temps)
            print("Meta freine ce robot : pause de 10 min, demande rendue aux autres", flush=True)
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


async def traiter_fourn(c, dem):
    try:
        corps = {"id": dem["id"], "resultat": await fournisseur.trouver(dem)}
    except Exception as e:
        print("erreur fournisseur :", type(e).__name__, flush=True); corps = {"id": dem["id"], "erreur": str(e)[:300]}
    for _ in range(3):
        try:
            r = await c.post(URL + "/api/admin/fourn/rendre", json=corps, headers=H)
            if r.status_code < 500: break
        except Exception:
            await asyncio.sleep(2)
    print(time.strftime("%H:%M:%S"), "fournisseur", "ok" if "resultat" in corps else "erreur", flush=True)


async def boucle_fourn(c, membres=False):
    # 14/12/2026 : membres=True = voie réservée aux clics des membres (les préparations prennent l'autre voie).
    # Une recherche fournisseur à la fois (AliExpress) ; tourne à côté des analyses de pubs.
    while time.time() < FIN:
        r = None
        try:
            r = await c.get(URL + "/api/admin/fourn/prendre" + ("?membres=1" if membres else ""), headers=H, timeout=40)
            dem = r.json().get("demande") if r.status_code == 200 else None
            if dem:
                await traiter_fourn(c, dem); continue
        except Exception as e:
            print("prendre fournisseur :", type(e).__name__, flush=True); await asyncio.sleep(10)
        # 13/12/2026 : le serveur attend lui-même jusqu'à 25 s ; si sa limite du jour est atteinte (réponse non 200), pause de 5 min.
        if r is not None and r.status_code != 200: await asyncio.sleep(300)


async def main():
    await moteur.demarrer()
    taches = TACHES
    # 13/12/2026 : le robot n° 1 surveille aussi les passages programmés que GitHub oublie, et met en file les robots suivants.
    if os.environ.get("ROBOT") == "1": asyncio.create_task(gardien.boucle(FIN))
    async with httpx.AsyncClient(timeout=20) as c:
        asyncio.create_task(pointer(c)); asyncio.create_task(surveiller_version(c))
        fourn = asyncio.gather(boucle_fourn(c), boucle_fourn(c, membres=True))   # 15/12/2026 : retour à 1 voie membres (à 2, le processeur partagé rendait chaque recherche 2 à 3 fois plus lente)
        while time.time() < FIN:
            r = None
            try:
                if time.time() < PAUSE_META: await asyncio.sleep(5); continue
                if len(taches) < 3:
                    r = await c.get(URL + "/api/admin/pubs/prendre?robot=" + ID, headers=H, timeout=40)
                    dem = r.json().get("demande") if r.status_code == 200 else None
                    if dem:
                        t = asyncio.create_task(traiter(c, dem)); taches.add(t); t.add_done_callback(taches.discard)
                        continue
            except Exception as e:
                print("prendre :", type(e).__name__, flush=True); await asyncio.sleep(10)
            if len(taches) >= 3: await asyncio.sleep(1)
            elif r is not None and r.status_code != 200: await asyncio.sleep(300)
        if taches: await asyncio.wait(taches, timeout=120)
        await asyncio.wait([fourn], timeout=90)

if __name__ == "__main__":
    asyncio.run(main())
