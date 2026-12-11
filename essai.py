"""Essai local : python essai.py "correcteur de posture:FR" [url_photo]"""
import asyncio, json, sys
import moteur
async def main():
    await moteur.demarrer()
    q, pays = sys.argv[1].rsplit(":", 1)
    r = await moteur.pubs(moteur.Demande(q, pays, sys.argv[2] if len(sys.argv) > 2 else None))
    print(f"{q} ({pays}) : {r['pubsTrouvees']} pubs sur le produit, temps {r['temps']}")
    for c in r["concurrents"]:
        f = c.get("fiche") or {}
        print(f"  {str(c['site']):28} {c['nbPubs']:3} pubs | {c['plusAncienne']:4} j | {c['maxVersions']} versions | ressemblance {c.get('ressemblance')} | prix {f.get('prix')} | {str(f.get('titre'))[:40]}")
    json.dump(r, open("resultat.json", "w"), ensure_ascii=False, indent=1)
asyncio.run(main())
