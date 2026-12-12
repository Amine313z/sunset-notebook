import asyncio, time, noms, moteur
async def main():
    await moteur.demarrer()
    for q in ["coorecteur de posture", "lampe coucher de soleil"]:
        v = noms.autres_noms(q, "FR"); t = time.time()
        r = await moteur.pubs(moteur.Demande(q, "ALL", None, None, v))
        print(q, "| noms", v, "|", round(time.time() - t), "s | pubs", r["pubsTrouvees"], "| concurrents", len(r["concurrents"]), flush=True)
        for c in r["concurrents"]:
            f = c.get("fiche") or {}
            print("   ", c.get("pays"), c.get("site"), "| pubs", c["nbPubs"], "| plus ancienne", c["plusAncienne"], "j |", (f.get("titre") or "")[:50], f.get("prix"), f.get("devise"), flush=True)
asyncio.run(main())
