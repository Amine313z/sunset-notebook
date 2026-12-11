"""Essai : python essai_fourn.py cas_fourn.json -> fourn.json"""
import asyncio, json, sys
import moteur, fournisseur
async def main():
    await moteur.demarrer()
    cas = json.load(open(sys.argv[1], encoding="utf-8")); out = []
    for c in cas:
        r = await fournisseur.trouver(c); r["cas"] = c; out.append(r)
        p = r["produits"][:3]
        print(f"{c['site']:22} {r['temps']:5}s lus {r['lus']:3} bloque {r['bloque']} | prov {(r['provenance'] or {}).get('type')} | delai {str(r['delaiAnnonce'])[:50]} | lecture {r.get('lecture')} skus {(r['provenance'] or {}).get('exemple')} | top {[x['ressemblance'] for x in p]}", flush=True)
    json.dump(out, open("fourn.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    await moteur.CLIENT.aclose()
asyncio.run(main())
