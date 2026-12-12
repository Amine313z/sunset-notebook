"""Essai local : python essai.py "correcteur de posture:FR" [url_photo]"""
import asyncio, json, sys
import moteur
async def main():
    await moteur.demarrer()
    parts = sys.argv[1].split(":")  # "produit:PAYS" ou "produit:PAYS:nom1|nom2|nom3"
    q, pays = parts[0], parts[1]
    var = [v for v in (parts[2].split("|") if len(parts) > 2 else []) if v]
    photo = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
    if photo == "auto":  # essai : la photo de fiche d'un concurrent joue le rôle de la photo du membre
        r0 = await moteur.pubs(moteur.Demande(q, pays, None, 6, var))
        photo = next(((c.get("fiche") or {}).get("photos") or [None])[0] for c in r0["concurrents"][2:] if (c.get("fiche") or {}).get("photos"))
        print("photo d'essai :", photo); moteur.CACHE.clear()
    import time as _t; t0 = _t.time(); dm = moteur.Demande(q, pays, photo, 6, var)
    async def partiel(r): print(f"1er affichage après {_t.time()-t0:.1f} s : {len(r['concurrents'])} concurrents", flush=True)
    dm.partiel = partiel
    r = await moteur.pubs(dm)
    print(f"{q} ({pays}) : {r['pubsTrouvees']} pubs sur le produit, temps {r['temps']}")
    for c in r["concurrents"]:
        f = c.get("fiche") or {}
        print(f"  {str(c['site']):28} {c['nbPubs']:3} pubs | {c['plusAncienne']:4} j | {c['maxVersions']} versions | ressemblance {c.get('ressemblance')} | prix {f.get('prix')} | {str(f.get('titre'))[:40]}")
    json.dump(r, open("resultat.json", "w"), ensure_ascii=False, indent=1)
    await moteur.CLIENT.aclose()
asyncio.run(main())
