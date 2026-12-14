"""14/12/2026 — Fenêtre Europe (Monark). Pour chaque best-seller US : est-il déjà poussé en pub en France, Allemagne,
Espagne, Italie ? Nom traduit dans chaque langue + photo très proche (CLIP), boutiques européennes distinctes.
Robot séparé de bestus.py : Meta bloque après ~230 pages, la vérification Europe faite en fin de passage ne lisait rien.
Ici, ~45 produits par passage (4 pages chacun, ~180 pages), les moins récemment vérifiés d'abord."""
import asyncio, os, re, time
import httpx
import moteur
import bestus
from bestus import en_europe, traduire, URL, CLE, H, ETAT


_TR = {}
def titres_fr(titres):
    """Nom affiché dans Monark : le vrai titre de la pub traduit en français (pas le nom tiré de l'adresse)."""
    import torch
    from transformers import MarianMTModel, MarianTokenizer
    if not titres: return []
    if not _TR: _TR["tok"], _TR["mod"] = MarianTokenizer.from_pretrained("Helsinki-NLP/opus-mt-en-fr"), MarianMTModel.from_pretrained("Helsinki-NLP/opus-mt-en-fr").eval()
    out = []
    for k in range(0, len(titres), 32):
        x = _TR["tok"](titres[k:k + 32], return_tensors="pt", padding=True, truncation=True, max_length=64)
        with torch.no_grad(): y = _TR["mod"].generate(**x, max_new_tokens=64, num_beams=2)
        out += [_TR["tok"].decode(t, skip_special_tokens=True) for t in y]
    return out
FR = re.compile(r"[éèêàçù]|\b(le|la|les|des|pour|avec|sans|et)\b", re.I)


async def main():
    n = int(os.environ.get("EUROPE_N") or 45)
    async with httpx.AsyncClient(timeout=60) as c:
        prods = (await c.get(URL + f"/api/admin/bestus/europe-liste?n={n}", headers=H)).json().get("produits") or []
    print("produits à vérifier :", len(prods), flush=True)
    if not prods: return
    await moteur.demarrer()
    trads = traduire(sorted({p["nom"] for p in prods if p.get("nom")}))
    # Titre de la pub (sans ™®©), traduit s'il n'est pas déjà en français ; sinon gardé tel quel.
    tits = [re.sub(r"[™®©]", "", p.get("titre") or "").strip() for p in prods]
    a_trad = [i for i, t in enumerate(tits) if len(t.split()) >= 2 and not FR.search(t)]
    for i, t in zip(a_trad, titres_fr([tits[i] for i in a_trad])): tits[i] = t
    for p, t in zip(prods, tits): p["titreFr"] = t if len(t) >= 3 else None
    t0, faits = time.time(), []
    for i, p in enumerate(prods):
        if ETAT["bloque"]: print("Meta bloque : arrêt, reprise au prochain passage", flush=True); break
        img = await moteur.charger_image(p.get("image") or "")
        vref = moteur.empreintes([img])[0] if img is not None else None
        eu = await en_europe(p, trads.get(p["nom"]) or {}, vref)
        nb = len({h for v in eu.values() for h in v.get("boutiques", [])})
        faits.append({"cle": p["cle"], "nomFr": p.get("titreFr"), "pays": eu})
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
