"""13/12/2026 — Tri des listes de Concurrents par niche (demande d'Amine : « que des bons produits de niche e-commerce »).
Pour chaque boutique de l'annuaire : le produit de sa pub (ou 3 produits de son catalogue public) est comparé aux niches
(photo + nom, CLIP). Une boutique dont aucun produit n'est de sa niche est retirée ; le robot des best-sellers la remplace.
APPLIQUER=1 pour retirer vraiment, sinon simple rapport. NICHE=jardin pour une seule niche."""
import asyncio, json, os
import moteur
from bestus import scores_niches, dans_niche, ANNUAIRE, URL, H

CLE_DE = {}
for k, v in ANNUAIRE.items(): CLE_DE.setdefault(v, []).append(k)   # maison -> [maison, sommeil]
CADEAU = ("gift card", "carte cadeau", "shipping protection", "insurance", "route ", "warranty", "tip")


async def produits_de(b, sem):
    p = b.get("produit") or {}
    if p.get("image"): return [(p["image"], p.get("titre") or "")]
    async with sem:
        try:
            r = await moteur.CLIENT.get(b["origine"] + "/products.json?limit=8", timeout=20)
            l = r.json().get("products", []) if r.status_code == 200 else []
        except Exception:
            l = []
    out = []
    for x in l:
        t = x.get("title") or ""
        if any(c in t.lower() for c in CADEAU) or not x.get("images"): continue
        out.append((x["images"][0]["src"], t))
        if len(out) == 3: break
    return out


async def juger(b, sem):
    prods = await produits_de(b, sem)
    cles = CLE_DE.get(b["niche"], [])
    if not prods or not cles: return None
    imgs = await asyncio.gather(*(moteur.charger_image(src) for src, _ in prods))
    oui, tops = 0, []
    for im, (_, t) in zip(imgs, prods):
        if im is None: continue
        best = scores_niches(moteur.empreintes([im])[0], t)
        if any(dans_niche(best, c) for c in cles): oui += 1
        tops.append((max(best, key=best.get), t[:60]))
    if not tops: return None
    return {"ok": oui > 0, "tops": tops}


async def main():
    import httpx
    niche = os.environ.get("NICHE") or None
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(URL + "/api/admin/bestus/tri", headers=H, json={"niche": niche})
        bts = r.json()["boutiques"]
    print("boutiques à juger :", len(bts), flush=True)
    sem = asyncio.Semaphore(4)
    retirer, garde, inconnu, rapport = [], 0, 0, []
    for i in range(0, len(bts), 20):
        lot = bts[i:i + 20]
        vs = await asyncio.gather(*(juger(b, sem) for b in lot))
        for b, v in zip(lot, vs):
            if v is None: inconnu += 1; continue
            if v["ok"]: garde += 1; continue
            raison = ", ".join(f"{t} ({k})" for k, t in v["tops"])
            retirer.append({"origine": b["origine"], "niche": b["niche"], "raison": raison})
            rapport.append(f"{b['niche']:16} {b['origine']:45} {raison}")
        print(f"{i + len(lot)}/{len(bts)} : gardées {garde}, hors niche {len(retirer)}, illisibles {inconnu}", flush=True)
    print("\n".join(rapport), flush=True)
    json.dump(retirer, open("tri.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    par = {}
    for x in retirer: par[x["niche"]] = par.get(x["niche"], 0) + 1
    print("hors niche par niche :", par, flush=True)
    if os.environ.get("APPLIQUER") == "1" and retirer:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(URL + "/api/admin/bestus/retirer", headers=H, json={"liste": retirer})
            print("retirées :", r.json(), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
