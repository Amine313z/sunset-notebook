"""Robot résident : prend les demandes en attente, les traite, renvoie le résultat. Tourne ~5 h 45."""
import asyncio, os, time, traceback
import httpx
import moteur, fournisseur

URL, CLE = os.environ["SERVEUR_URL"].rstrip("/"), os.environ["SERVEUR_CLE"]
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}
FIN = time.time() + float(os.environ.get("DUREE_MIN", "345")) * 60


_TRAD = {}
LANGUE_PAYS = {"FR": "fr", "BE": "fr", "CH": "fr", "DE": "de", "ES": "es", "IT": "it", "NL": "nl"}
def en_anglais(q, pays="FR"):
    """Nom du produit traduit en anglais (Opus-MT, Helsinki-NLP, CC BY 4.0, gratuit)."""
    try:
        code = LANGUE_PAYS.get(pays, "fr"); nom = f"Helsinki-NLP/opus-mt-{code}-en"
        if nom not in _TRAD:
            from transformers import MarianMTModel, MarianTokenizer
            _TRAD[nom] = (MarianTokenizer.from_pretrained(nom), MarianMTModel.from_pretrained(nom).eval())
        tok, mod = _TRAD[nom]
        import torch
        with torch.no_grad():
            out = mod.generate(**tok([q], return_tensors="pt", truncation=True), max_new_tokens=16)
        t = tok.decode(out[0], skip_special_tokens=True).strip().strip(".").lower()
        return t if 3 <= len(t) <= 50 and t != q.lower() else None
    except Exception as e:
        print("traduction :", type(e).__name__, flush=True); return None


async def traiter(c, dem):
    try:
        var = [v for v in (dem.get("variantes") or []) if v][:3]
        if len(var) < 3 and (dem.get("pays") or "FR") not in ("US", "GB", "CA", "AU"):
            t = await asyncio.to_thread(en_anglais, dem.get("q") or "", dem.get("pays") or "FR")
            if t and t not in [v.lower() for v in var]: var.append(t)
        res = await moteur.pubs(moteur.Demande(dem.get("q"), dem.get("pays"), dem.get("image"), dem.get("concurrents"), var[:3]))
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


async def boucle_fourn(c):
    # Une recherche fournisseur à la fois (AliExpress) ; tourne à côté des analyses de pubs.
    while time.time() < FIN:
        try:
            r = await c.get(URL + "/api/admin/fourn/prendre", headers=H)
            dem = r.json().get("demande") if r.status_code == 200 else None
            if dem:
                await traiter_fourn(c, dem); continue
        except Exception as e:
            print("prendre fournisseur :", type(e).__name__, flush=True)
        await asyncio.sleep(3)


async def main():
    await moteur.demarrer()
    taches = set()
    async with httpx.AsyncClient(timeout=20) as c:
        fourn = asyncio.create_task(boucle_fourn(c))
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
        await asyncio.wait([fourn], timeout=90)

if __name__ == "__main__":
    asyncio.run(main())
