"""Essai local : python essai.py "correcteur de posture:FR" [url_photo]"""
import asyncio, json, sys
import moteur
async def main():
    await moteur.demarrer()
    q, pays = sys.argv[1].rsplit(":", 1)
    photo = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
    if photo == "auto":  # essai : la photo de fiche d'un concurrent joue le rôle de la photo du membre
        r0 = await moteur.pubs(moteur.Demande(q, pays))
        photo = next(((c.get("fiche") or {}).get("photos") or [None])[0] for c in r0["concurrents"][2:] if (c.get("fiche") or {}).get("photos"))
        print("photo d'essai :", photo); moteur.CACHE.clear()
    r = await moteur.pubs(moteur.Demande(q, pays, photo))
    print(f"{q} ({pays}) : {r['pubsTrouvees']} pubs sur le produit, temps {r['temps']}")
    for c in r["concurrents"]:
        f = c.get("fiche") or {}
        print(f"  {str(c['site']):28} {c['nbPubs']:3} pubs | {c['plusAncienne']:4} j | {c['maxVersions']} versions | ressemblance {c.get('ressemblance')} | prix {f.get('prix')} | {str(f.get('titre'))[:40]}")
    json.dump(r, open("resultat.json", "w"), ensure_ascii=False, indent=1)
    await moteur.CLIENT.aclose()
asyncio.run(main())
