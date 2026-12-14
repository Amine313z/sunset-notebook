"""13/12/2026 — Tri des listes de Concurrents par niche (demande d'Amine : « que des bons produits de niche e-commerce »).
Pour chaque boutique de l'annuaire : le produit de sa pub (ou 3 produits de son catalogue public) est comparé aux niches
(photo + nom, CLIP). Une boutique dont aucun produit n'est de sa niche est retirée ; le robot des best-sellers la remplace.
APPLIQUER=1 pour retirer vraiment, sinon simple rapport. NICHE=jardin pour une seule niche."""
import asyncio, json, os, re
import torch
import moteur
import bestus
from bestus import scores_niches, dans_niche, ANNUAIRE, URL, H

# Plus de repères par niche (un vrai magasin de jardin vend aussi des tuyaux, des graines, des abris...).
PLUS_ETIQ = {
    "jardin": ["a garden hose", "a garden water timer", "a garden shed", "a plant pot", "patio furniture", "a seed packet", "a greenhouse",
               "a lawn mower", "a barbecue grill", "a potted plant", "a hedge trimmer"],
    "maison": ["a cushion", "a vase", "a candle", "a rug", "furniture"],
    "cuisine": ["a knife set", "a frying pan", "a coffee maker"],
    "beaute": ["a hair dryer", "a nail kit", "a face serum"],
    "sport": ["a dumbbell", "a bicycle", "a resistance band"],
}
for k, l in PLUS_ETIQ.items(): bestus.ETIQUETTES[k] = bestus.ETIQUETTES[k] + l
# Mots du nom du produit qui suffisent à le garder dans sa niche (anglais, français, allemand, italien, espagnol).
MOTS = {
    "jardin": "garden jardin garten giardino jardín hose tuyau arrosage watering sprinkler lawn pelouse mower tondeuse seed graine semence planter plante plant pot greenhouse serre shed abri patio outdoor extérieur solar solaire pool piscine hydropon grow light compost mulch pruner secateur sécateur débroussailleuse trimmer rake râteau shovel pelle bulb bulbe tomato tomate olive potting rempotage bbq grill barbecue irrigation weed tunnel bonsai timer nozzle sprayer pulvérisateur",
    "maison": "home maison lamp lampe decor déco storage rangement cleaning nettoyage vacuum aspirateur candle bougie vase cushion coussin pillow oreiller blanket couverture rug tapis curtain rideau furniture meuble bed towel serviette mop organizer shelf étagère",
    "cuisine": "kitchen cuisine cook cuisson knife couteau pan poêle casserole blender mixeur coffee café grill bbq utensil ustensile baking pâtisserie cutting opener ouvre-boîte container contenant lunch tupperware",
    "animaux": "dog chien cat chat pet animal collar collier leash laisse litter litière aquarium bird oiseau puppy chiot kitten horse cheval harness harnais",
    "beaute-outils": "hair cheveux skin peau beauty beauté makeup maquillage nail ongle brush brosse curl boucle straightener lisseur dryer sèche serum sérum face visage lash cils massag",
    "sport-fitness": "fitness gym workout yoga dumbbell haltère kettlebell resistance élastique pilates running bike vélo training entraînement muscle rower rameur treadmill sport push-up pushup massage massager",
    "voiture": "car voiture auto vehicle véhicule tesla dashcam seat siège steering volant tire pneu windshield pare-brise truck moto",
    "bebe": "baby bébé infant nourrisson toddler stroller poussette diaper couche nursery kid enfant crib berceau pacifier tétine biberon",
    "gadgets-tech": "phone téléphone iphone charger chargeur usb wireless bluetooth smart led camera caméra speaker enceinte headphone écouteur drone gadget magsafe tablet laptop",
    "bureau-gaming": "desk bureau office gaming gamer keyboard clavier mouse souris monitor écran chair chaise laptop stand support controller manette",
    "mode-accessoires": "shirt dress robe jacket veste hoodie sweat pants pantalon jeans bag sac jewelry bijou necklace collier ring bague bracelet watch montre sunglasses lunettes shoe chaussure sneaker hat casquette wallet portefeuille scarf écharpe socks chaussettes",
}
MOTS = {k: v.split() for k, v in MOTS.items()}


def mot_de_niche(titre, niche):
    import re
    t = " " + re.sub(r"[^\w\s-]", " ", (titre or "").lower()) + " "
    return any((" " + m) in t for m in MOTS.get(niche, []))

CLE_DE = {}
for k, v in ANNUAIRE.items(): CLE_DE.setdefault(v, []).append(k)   # maison -> [maison, sommeil]
CADEAU = ("gift card", "carte cadeau", "shipping protection", "insurance", "route ", "warranty", "tip")


# 14/12/2026 (Amine) : pas de grandes marques ni de boutiques généralistes. Un catalogue de 250 produits ou plus = magasin
# généraliste ou grande enseigne, pas une boutique de niche comme ses exemples (fontaine à chat, correcteur de posture...).
SEVERE = os.environ.get("SEVERE", "1") == "1"   # 14/12/2026 : règles sévères validées par Amine (« Oui, applique »)
BANAL_SEUIL = float(os.environ.get("BANAL_SEUIL") or (0.0 if SEVERE else 0.03))   # 14/12/2026 soir (Amine : « drap, plante, c'est nul ») : 0.03 -> 0.0, plus sévère
GROS_CATALOGUE = 500   # 14/12/2026 (Amine) : 500 produits ou plus = grande marque / généraliste
NOUVEAU = True   # 14/12/2026 : retrait des grandes marques validé par Amine (seuil 500) ; le rangement dans une autre niche est coupé (2 erreurs sur 3)


async def produits_de(b, sem):
    p = b.get("produit") or {}
    async with sem:
        try:
            r = await moteur.CLIENT.get(b["origine"] + "/products.json?limit=250", timeout=25)
            l = r.json().get("products", []) if r.status_code == 200 else []
            if len(l) >= 250:   # 2e page pour savoir si la boutique a 500 produits ou plus
                r2 = await moteur.CLIENT.get(b["origine"] + "/products.json?limit=250&page=2", timeout=25)
                if r2.status_code == 200: l = l + r2.json().get("products", [])
        except Exception:
            l = []
    b["_catalogue"] = len(l) if l else None
    # 14/12/2026 (Amine : « que des produits de niche ») : on juge le VRAI produit de la boutique (photo et nom de sa fiche),
    # pas l'image ni le texte de la pub. Le lien de la pub donne la fiche (/products/<handle>), déjà dans le catalogue lu.
    m = re.search(r"/products/([^/?#]+)", p.get("url") or "")
    if m and l:
        x = next((x for x in l if x.get("handle") == m.group(1)), None)
        if x and x.get("images"):
            prix = [float(v["price"]) for v in x.get("variants") or [] if v.get("price")]
            b["_vrai"] = {"origine": b["origine"], "url": p["url"], "titre": x.get("title") or "", "image": x["images"][0]["src"], "prix": min(prix) if prix else None}
            return [(x["images"][0]["src"], x.get("title") or "")]
    if p.get("image"): return [(p["image"], p.get("titre") or "")]
    out = []
    for x in l:
        t = x.get("title") or ""
        if any(c in t.lower() for c in CADEAU) or not x.get("images"): continue
        out.append((x["images"][0]["src"], t))
        if len(out) == 3: break
    return out


# 14/12/2026 (Amine : « produits trop banals ») : produit de tous les jours ou produit gagnant (résout un problème, effet « wow ») ?
# Pour l'instant en ESSAI seulement : affiché dans le rapport (« (banal) »), rien n'est retiré avant validation d'Amine.
BANAL = ["a plain t-shirt", "a plain sweater", "a scented candle", "a coffee mug", "a sofa", "a bed with sheets", "a plain dress",
         "a pair of sneakers", "a plain bag", "a picture frame", "a vase", "a rug on the floor", "plain socks", "a lamp", "a chair",
         "folded bed sheets", "a duvet cover", "a pillow", "a towel", "a blanket", "a potted plant", "a houseplant", "flowers",
         "a bag of soil", "a packet of seeds", "a hoodie", "a pair of jeans", "a cushion", "a curtain"]
MOTS_UTILES = re.compile(r"\b(anti|ergonomic|ergonomique|posture|cooling|rafra[iî]chissant|relief|cpap|snor\w*|ronfl\w*|orthop\w*|cervical|massag\w*|vibration|"
                         r"therap\w*|heated|chauffant|led|smart|wireless|sans fil|rechargeable|automatic|automatique|projector|projecteur|sensor|capteur)\b", re.I)
# Mots du nom d'un produit de tous les jours : retiré même si la photo hésite (sauf vrai produit gagnant, note < -0.05).
MOTS_BANALS = re.compile(r"\b(sheets?|duvet|pillow ?cases?|comforter|bedding|linen|candles?|t-?shirts?|tees?|hoodies?|sweatshirt|socks|mugs?|rugs?|towels?|"
                         r"plants?|seeds?|soil|bulbs?|flowers?|bouquet|curtains?|cushions?|throw|draps?|housse de couette|taies?|bougies?|plantes?|graines|terreau|coussins?|rideaux?)\b", re.I)
GAGNANT = ["an innovative gadget that solves an everyday problem", "a clever problem-solving product shown in use",
           "a new invention demonstrated by a person", "a product with a surprising before and after result", "a smart device with a unique feature"]
_BG, BANALS = {}, []
def banal(vimg, titre):
    if not _BG: _BG["b"], _BG["g"] = bestus.textes_emb(["a photo of " + x for x in BANAL]), bestus.textes_emb(["a photo of " + x for x in GAGNANT])
    sb, sg = float((vimg @ _BG["b"].T).max()), float((vimg @ _BG["g"].T).max())
    return sb - sg


async def juger(b, sem):
    prods = await produits_de(b, sem)
    cles = CLE_DE.get(b["niche"], [])
    if not prods or not cles: return None
    imgs = await asyncio.gather(*(moteur.charger_image(src) for src, _ in prods))
    oui, tops, ailleurs, ecarts = 0, [], {}, []
    for im, (_, t) in zip(imgs, prods):
        if im is None: continue
        e = moteur.empreintes([im])[0]; ecarts.append(banal(e, t))
        best = scores_niches(e, t)
        top = max(best, key=best.get)
        if any(dans_niche(best, c) for c in cles) or (top != "hors" and mot_de_niche(t, b["niche"])): oui += 1
        # Autre niche de l'annuaire où ce produit irait (photo dans la niche ET un mot du nom qui le confirme).
        v = ANNUAIRE.get(top)
        if v and v != b["niche"] and dans_niche(best, top) and mot_de_niche(t, v): ailleurs[v] = ailleurs.get(v, 0) + 1
        tops.append((top, t[:60]))
    if not tops: return None
    vers = None and max(ailleurs, key=ailleurs.get) if ailleurs and not oui and ailleurs[max(ailleurs, key=ailleurs.get)] * 2 >= len(tops) else None
    gros = (b.get("_catalogue") or 0) >= GROS_CATALOGUE
    bn = round(ecarts[0], 3) if ecarts else None
    titre0 = prods[0][1] if prods else ""
    # Produit qui résout un problème (anti-ronflement, posture, rafraîchissant...) : gardé même si la photo ressemble à un objet courant.
    utile = bool(MOTS_UTILES.search(titre0 or "")) and not MOTS_BANALS.search(titre0 or "")
    est_banal = bn is not None and ((bn > BANAL_SEUIL and not (SEVERE and utile)) or (SEVERE and not utile and MOTS_BANALS.search(titre0 or "") and bn > -0.05))
    return {"banal": bn, "est_banal": est_banal, "ok": oui > 0 and not gros and not est_banal, "dans": oui > 0, "tops": tops, "vers": vers, "gros": gros}


# 14/12/2026 (Amine) : noms des produits en français dans Monark (traduction locale gratuite, modèle Helsinki-NLP opus-mt-en-fr).
_TR = {}
def en_francais(titres):
    if not titres: return []
    if not _TR:
        from transformers import MarianMTModel, MarianTokenizer
        _TR["tok"] = MarianTokenizer.from_pretrained("Helsinki-NLP/opus-mt-en-fr"); _TR["mod"] = MarianMTModel.from_pretrained("Helsinki-NLP/opus-mt-en-fr")
    out = []
    for k in range(0, len(titres), 32):
        lot = titres[k:k + 32]
        x = _TR["tok"](lot, return_tensors="pt", padding=True, truncation=True, max_length=96)
        with torch.no_grad(): y = _TR["mod"].generate(**x, max_new_tokens=96)
        out += [_TR["tok"].decode(t, skip_special_tokens=True) for t in y]
    return out
FR = re.compile(r"[éèêàçù]|\b(le|la|les|des|pour|avec|sans|et)\b", re.I)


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
            if v.get("banal") is not None: BANALS.append((v["banal"], b["niche"], b["origine"], (v["tops"] or [("", "")])[0][1]))
            if v["ok"]: garde += 1; print(f"(garde) {b['niche']:16} {b['origine']:45} {(v['tops'] or [('', '')])[0][1]} [{v['banal']}]", flush=True); continue
            raison = ", ".join(f"{t} ({k})" for k, t in v["tops"])
            x = {"origine": b["origine"], "niche": b["niche"], "raison": raison}
            if v.get("est_banal") and not v["gros"]: x["raison"] = f"produit banal ({v['banal']:+.3f}) : " + raison
            if v["gros"]: x["raison"] = f"grande marque ou boutique généraliste ({b.get('_catalogue')} produits ou plus) : " + raison
            elif v["vers"]: x["vers"] = v["vers"]; x["raison"] = f"rangée dans {v['vers']} : " + raison
            if not NOUVEAU:
                # Règles du 13/12 seulement (retrait si hors niche) ; les nouvelles décisions sont affichées pour validation.
                if v["gros"] or v["vers"]: rapport.append(f"(essai) {b['niche']:16} {b['origine']:45} {x['raison']}")
                if v["dans"]: garde += 1; continue
                x = {"origine": b["origine"], "niche": b["niche"], "raison": raison}
            retirer.append(x)
            rapport.append(f"{b['niche']:16} {b['origine']:45} {x['raison']}")
        print(f"{i + len(lot)}/{len(bts)} : gardées {garde}, hors niche {len(retirer)}, illisibles {inconnu}", flush=True)
    print("\n".join(rapport), flush=True)
    # Essai « banal » : les 40 plus banales et les 20 plus « gagnantes », pour régler le seuil avec Amine.
    BANALS.sort(reverse=True)
    print("\n(banal) plus banales :", flush=True)
    for x in BANALS[:40]: print(f"(banal) {x[0]:+.3f} {x[1]:16} {x[2]:45} {x[3]}", flush=True)
    print("(banal) plus gagnantes :", flush=True)
    for x in BANALS[-20:]: print(f"(banal) {x[0]:+.3f} {x[1]:16} {x[2]:45} {x[3]}", flush=True)
    json.dump(retirer, open("tri.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # Vrais produits des boutiques gardées : nom, photo et prix affichés dans Monark à la place du texte de la pub.
    partis = {x["origine"] for x in retirer}
    vrais = [b["_vrai"] for b in bts if b.get("_vrai") and b["origine"] not in partis]
    print("vrais produits lus :", len(vrais), flush=True)
    for v in vrais: v["titre"] = re.sub(r"[™®©]", "", v["titre"]).strip()
    # Noms de 3 mots ou plus seulement : un nom court est souvent une marque (« Bullseye Blower »), gardé tel quel.
    a_traduire = [v for v in vrais if not FR.search(v["titre"]) and len(v["titre"].split()) >= 3]
    for v, t in zip(a_traduire, en_francais([v["titre"] for v in a_traduire])): v["titre_fr"] = t
    for v in vrais: v.setdefault("titre_fr", v["titre"])
    for v in vrais[:25]: print(f"(fr) {v['titre'][:60]:60} -> {v['titre_fr'][:60]}", flush=True)
    if URL and vrais and os.environ.get("APPLIQUER") == "1":
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                for k in range(0, len(vrais), 500):
                    r = await c.post(URL + "/api/admin/bestus/vrais", headers=H, json={"liste": vrais[k:k + 500]})
                    print("vrais produits envoyés :", r.status_code, r.text[:120], flush=True)
        except Exception as e: print("vrais produits : envoi impossible", e, flush=True)
    par = {}
    for x in retirer: par[x["niche"]] = par.get(x["niche"], 0) + 1
    print("hors niche par niche :", par, flush=True)
    if os.environ.get("APPLIQUER") == "1" and retirer:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(URL + "/api/admin/bestus/retirer", headers=H, json={"liste": retirer})
            print("retirées :", r.json(), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
