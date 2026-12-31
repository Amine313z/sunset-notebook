"""Best-sellers des États-Unis : pubs Meta actives depuis longtemps, par niche, et présence du même produit en Europe.
Lecture de la bibliothèque publique de pubs (même méthode que moteur.py). Rien n'est acheté, aucune connexion.
Utilisation : python bestus.py [niches séparées par des virgules] -> bestus.json (ENVOYER=1 : envoi au serveur)
"""
import asyncio
import json, os, random, re, sys, time
from urllib.parse import quote, urlparse

import httpx, numpy as np
import moteur

# Mots de recherche US par niche (anglais). Choix du service (à valider) : larges, pour ramener des produits variés.
NICHES = {
    "maison": ["home gadget", "home organization", "led lamp", "cleaning tool"],
    "cuisine": ["kitchen gadget", "kitchen tool", "cooking gadget", "kitchen organizer"],
    "animaux": ["dog accessories", "cat toy", "pet grooming", "dog toy", "pet hair remover"],
    "beaute": ["face massager", "hair tool", "beauty device"],
    "sport": ["home workout", "fitness equipment", "posture"],
    "voiture": ["car accessories", "car gadget", "car cleaning", "car organizer"],
    "bebe": ["baby essentials", "baby gadget", "baby sleep", "toddler toy"],
    "gadgets": ["useful gadget", "tech gadget", "phone accessories", "smart gadget"],
    "bureau": ["desk accessories", "gaming accessories", "desk setup", "office gadget"],
    "jardin": ["garden tool", "outdoor solar light", "garden gadget", "plant care"],
    "sommeil": ["sleep pillow", "neck pillow", "sleep better"],
}
NICHES["mode"] = ["women accessories", "jewelry", "handbag", "women clothing", "sunglasses"]
# 14/12/2026 (80 à 100 concurrents par niche) : plus de mots par niche, tournés à chaque passage (4 passages par jour).
# Chaque passage lit 4 mots aux États-Unis et 2 dans les autres pays ; en 2 jours tous les mots ont été lus.
PLUS_MOTS = {
    "maison": ["problem solving gadget", "home hack", "space saving", "smart home device", "bathroom gadget", "laundry gadget"],
    "cuisine": ["kitchen hack", "food storage", "vegetable chopper", "smart kitchen", "coffee gadget", "meal prep"],
    "animaux": ["dog harness", "cat litter", "pet feeder", "dog bed", "pet camera", "dog training"],
    "beaute": ["skincare device", "hair removal", "led mask", "hair straightener brush", "nail kit", "teeth whitening"],
    "sport": ["resistance bands", "massage gun", "ab workout", "yoga accessories", "recovery tool", "pilates"],
    "voiture": ["car vacuum", "phone holder car", "dash cam", "car seat gap", "tire inflator", "car interior"],
    "bebe": ["baby monitor", "baby carrier", "baby bottle", "montessori toy", "baby safety", "baby bath"],
    "gadgets": ["portable charger", "wireless earbuds", "mini projector", "magnetic phone", "smart tracker", "neck fan"],
    "bureau": ["ergonomic", "monitor light", "desk organizer", "keyboard", "cable management", "laptop stand"],
    "jardin": ["garden hose", "plant pot", "solar fountain", "lawn tool", "pest control", "outdoor lighting"],
    "sommeil": ["sleep mask", "white noise", "cooling pillow", "anti snoring", "sleep aid", "mouth tape"],
    "mode": ["minimalist wallet", "hair accessories", "shapewear", "watch", "earrings", "travel bag"],
}
# 14/12/2026 soir (500 boutiques par niche, du neuf chaque jour) : ~30 mots par niche, produits qui règlent un problème,
# tournés à chaque passage (8 par jour, toutes les 3 h) : chaque page lue tombe plus souvent sur des boutiques jamais vues.
PLUS_MOTS2 = {
    "maison": ["shower filter", "drain cleaner", "lint remover", "fabric shaver", "window cleaning robot", "electric scrubber", "mold remover", "door draft stopper",
               "motion sensor light", "cordless vacuum", "steam cleaner", "dehumidifier", "air purifier", "water leak detector", "fridge organizer", "under sink organizer",
               "closet organizer", "shoe rack", "wall mounted", "self cleaning", "odor eliminator", "heated blanket", "cooling blanket"],
    "cuisine": ["electric spice grinder", "jar opener", "garlic press", "salad spinner", "air fryer accessories", "oil sprayer", "egg cooker", "rice cooker", "milk frother",
                "portable blender", "knife sharpener", "vacuum sealer", "herb keeper", "splatter guard", "smart thermometer", "dish rack", "pasta maker", "ice maker", "waffle maker"],
    "animaux": ["dog paw cleaner", "cat water fountain", "automatic feeder", "self cleaning litter box", "dog anxiety", "no pull harness", "pet stairs", "dog car seat",
                "cat scratcher", "lick mat", "dog dental", "pet deshedding", "gps dog collar", "bark collar", "dog cooling mat", "interactive cat toy", "dog water bottle"],
    "beaute": ["microcurrent device", "red light therapy", "gua sha", "scalp massager", "ipl hair removal", "hair growth", "heated eyelash curler", "facial steamer",
               "blackhead remover", "derma roller", "electric toothbrush", "water flosser", "under eye", "lip plumper device", "cordless hair straightener", "auto hair curler"],
    "sport": ["posture corrector", "knee sleeve", "back stretcher", "foam roller", "smart jump rope", "ab roller", "pull up bar", "adjustable dumbbell", "walking pad",
              "neck stretcher", "grip strengthener", "compression boots", "ems trainer", "balance board", "push up board", "hip trainer"],
    "voiture": ["car trash can", "seat back organizer", "car air purifier", "windshield cover", "car sun shade", "jump starter", "tire pressure", "car scratch remover",
                "steering wheel cover", "magsafe car mount", "carplay adapter", "car cup holder", "trunk organizer", "car seat cushion", "headlight restoration"],
    "bebe": ["baby sound machine", "baby food maker", "bottle warmer", "baby swaddle", "teething toy", "baby walker", "baby gate", "nursing pillow", "baby nail trimmer",
             "baby nasal aspirator", "sensory toy", "busy board", "baby play mat", "potty training", "kids tablet", "toddler bed rail"],
    "gadgets": ["phone stand", "magsafe wallet", "bluetooth tracker", "mini printer", "portable monitor", "translator earbuds", "smart ring", "ring light",
                "power bank magsafe", "phone cooler", "label maker", "smart plug", "digital photo frame", "night vision", "rechargeable lighter", "usb fan"],
    "bureau": ["monitor arm", "footrest", "lumbar support", "wrist rest", "desk mat", "under desk treadmill", "vertical mouse", "headphone stand", "laptop cooling pad",
               "webcam light", "cable tray", "desk shelf", "gaming chair", "mechanical keyboard", "stream deck", "controller holder"],
    "jardin": ["solar string lights", "garden kneeler", "weed puller", "hose reel", "drip irrigation", "mosquito repellent", "bird feeder camera", "pool cleaner",
               "patio heater", "outdoor shower", "garden sprayer", "raised garden bed", "compost bin", "solar pathway lights", "lawn edger"],
    "sommeil": ["anti snore", "sleep headphones", "weighted blanket", "sunrise alarm", "chin strap", "cervical pillow", "bed fan", "mattress topper cooling",
                "sleep tracker", "nasal strips", "knee pillow", "wedge pillow"],
    "mode": ["anti theft bag", "tech organizer", "rfid wallet", "phone crossbody", "heated vest", "compression socks", "posture bra", "blue light glasses",
             "travel organizer", "packing cubes", "belt bag", "smart watch band", "hair clip", "seamless underwear"],
}
for _n, _l in PLUS_MOTS2.items(): PLUS_MOTS[_n] = PLUS_MOTS.get(_n, []) + [m for m in _l if m not in PLUS_MOTS.get(_n, [])]
_passe = int(time.time() // 10800)   # 14/12 soir : 3 h (8 passages par jour)
TOUS_MOTS = {}
for _n, _l in PLUS_MOTS.items():
    _tous = NICHES[_n] + [m for m in _l if m not in NICHES[_n]]
    TOUS_MOTS[_n] = _tous
    NICHES[_n] = [_tous[(_passe * 4 + i) % len(_tous)] for i in range(4)]
CONNUES = set()   # 16/12/2026 (levier 2) : boutiques déjà connues du service


def choisir_mots():
    """16/12/2026 (levier 2) : 3 mots qui ont le plus rapporté de nouvelles boutiques + 1 mot à tour de rôle (pour en essayer d'autres)."""
    stats = MEMOIRE.get("_mots", {}).get("m", {})
    def rend(m):
        x = stats.get(m) or {}
        return (x.get("nouvelles", 0) + 1) / (x.get("essais", 0) + 2)
    for n, tous in TOUS_MOTS.items():
        if n not in NICHES: continue
        tete = [m for m in NICHES[n] if m not in tous]          # recherches de membres ajoutées en tête
        meilleurs = sorted(tous, key=lambda m: -rend(m))[:3]
        autres = [m for m in tous if m not in meilleurs]
        essai = autres[_passe % len(autres)] if autres else None
        NICHES[n] = tete + meilleurs + ([essai] if essai else [])


def noter_mot(mot, nouvelles):
    d = MEMOIRE.setdefault("_mots", {"t": time.time(), "m": {}}); d["t"] = time.time()
    x = d["m"].setdefault(mot, {"essais": 0, "nouvelles": 0})
    x["essais"] += 1; x["nouvelles"] += nouvelles
# Mêmes niches lues en France (boutiques de Concurrents).
NICHES_FR = {
    "maison": ["rangement maison", "lampe led", "nettoyage maison"], "cuisine": ["ustensile cuisine", "gadget cuisine"],
    "animaux": ["accessoire chien", "jouet chat"], "beaute": ["appareil visage", "brosse cheveux"], "sport": ["fitness maison", "correcteur posture"],
    "voiture": ["accessoire voiture"], "bebe": ["accessoire bébé"], "gadgets": ["gadget utile"], "bureau": ["accessoire bureau", "accessoire gaming"],
    "jardin": ["outil jardin", "lampe solaire"], "sommeil": ["oreiller", "coussin cervical"], "mode": ["bijoux femme", "sac à main"],
}
# Niche du robot -> niche de l'annuaire de Concurrents.
ANNUAIRE = {"maison": "maison", "cuisine": "cuisine", "animaux": "animaux", "beaute": "beaute-outils", "sport": "sport-fitness", "voiture": "voiture",
            "bebe": "bebe", "gadgets": "gadgets-tech", "bureau": "bureau-gaming", "jardin": "jardin", "sommeil": "maison", "mode": "mode-accessoires"}
# Mots en plus, lus seulement pour remplacer les boutiques masquées d'une niche (une recherche US + une FR par tour).
PLUS = {
    "maison": [("bathroom organizer", "accessoire salle de bain"), ("home decor lamp", "décoration maison"), ("shower head", "pommeau de douche"), ("storage box", "boîte de rangement"), ("night light", "veilleuse"), ("towel", "serviette microfibre")],
    "cuisine": [("kitchen organizer", "rangement cuisine"), ("knife set", "couteau cuisine"), ("coffee", "accessoire café"), ("food storage", "boîte conservation"), ("blender", "blender portable")],
    "animaux": [("dog bed", "panier chien"), ("cat litter", "litière chat"), ("dog harness", "harnais chien"), ("pet hair", "poils animaux"), ("cat tree", "arbre à chat")],
    "beaute-outils": [("skincare device", "appareil soin visage"), ("hair dryer brush", "brosse soufflante"), ("nail kit", "kit ongles"), ("led mask", "masque led"), ("teeth whitening", "blanchiment dents")],
    "sport-fitness": [("resistance bands", "élastique musculation"), ("massage gun", "pistolet massage"), ("yoga mat", "tapis yoga"), ("knee brace", "genouillère"), ("pilates", "pilates maison")],
    "voiture": [("car cleaning", "nettoyage voiture"), ("car phone holder", "support téléphone voiture"), ("car organizer", "rangement voiture"), ("dash cam", "caméra voiture")],
    "bebe": [("baby sleep", "sommeil bébé"), ("baby carrier", "porte bébé"), ("baby bottle", "biberon"), ("toddler toy", "jouet éveil")],
    "gadgets-tech": [("phone accessories", "accessoire téléphone"), ("wireless charger", "chargeur sans fil"), ("smart gadget", "objet connecté"), ("mini projector", "mini projecteur")],
    "bureau-gaming": [("ergonomic chair", "chaise ergonomique"), ("desk organizer", "organisateur bureau"), ("gaming setup", "setup gaming"), ("standing desk", "bureau assis debout")],
    "jardin": [("garden hose", "tuyau arrosage"), ("planter", "jardinière"), ("bird feeder", "mangeoire oiseaux"), ("pool accessories", "accessoire piscine")],
    "mode-accessoires": [("women bag", "sac femme"), ("sunglasses", "lunettes de soleil"), ("watch", "montre"), ("hair accessories", "accessoire cheveux"), ("wallet", "portefeuille")],
}
# Choix du service (à valider) : ce qui n'est pas une boutique de produits pour particuliers.
PAS_ECOM = re.compile(r"\b(gym|gyms|health club|fitness club|studio|studios|clinic|dental|chiropractic|physio|insurance|realty|real estate|mortgage|loan|"
                      r"course|courses|coaching|webinar|masterclass|academy|consult|agency|corporation|corp|industrial|industries|abrasives?|wholesale|b2b|"
                      r"supply co|manufacturing|contractor|plumbing|hvac|roofing|dealership|church|university|school|hospital)\b", re.I)
RARES_PAR_NICHE = 15  # boutiques US par niche dont le produit est cherché en Europe (le reste garde son classement normal)
# Pays lus en plus des États-Unis : Amérique, Europe, Asie (pays où les pubs sont surtout en anglais pour l'Asie).
TOUS_PAYS = ["CA", "GB", "AU", "FR", "DE", "NL", "ES", "IT", "IE"]   # 13/12/2026 : anglophones et Europe seulement
# 13/12 : Meta bloque après ~300 pages d'affilée. Chaque nuit : US + 3 pays à tour de rôle (tout est couvert en 3 nuits).
_tour = (int(time.time() // 28800)) % 3   # 13/12 : 3 passages par jour, pays différents à chaque passage
PAYS_SCAN = TOUS_PAYS[_tour * 3:_tour * 3 + 3]
ETAT = {"vides": 0, "pause": False, "bloque": False, "pages": 0}
CACHE_BOUT = {}
# Mémoire des boutiques vérifiées : {hote: {"t": horodatage, "pubs": [{"slug", "jours", "versions"}]}}
# 14/12/2026 : FICHIER_VERIF était défini plus bas, la mémoire n'était donc jamais relue (ordre des niches et boutiques déjà vérifiées perdus).
FICHIER_VERIF, VERIF_GARDE = "verif_cache.json", 3 * 86400
try:
    MEMOIRE = {h: v for h, v in json.load(open(FICHIER_VERIF, encoding="utf-8")).items() if time.time() - v.get("t", 0) < VERIF_GARDE}
except Exception:
    MEMOIRE = {}


def sauver_memoire():
    try: json.dump(MEMOIRE, open(FICHIER_VERIF, "w", encoding="utf-8"))
    except Exception as e: print("mémoire non sauvée :", e, flush=True)


async def bloquer(raison):
    """17/12/2026 (robots Meta GitHub) : arrêt immédiat des lectures Meta de ce passage, pause de 2 h notée sur le serveur."""
    if ETAT["bloque"]: return
    ETAT["bloque"] = True
    print(f"Meta : blocage ({raison}) après {ETAT['pages']} pages : arrêt des lectures, pause de 2 h pour {ROBOT_ID}", flush=True)
    if URL and CLE:
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(URL + "/api/admin/bestus/meta-pause", json={"robot": ROBOT_ID, "raison": raison[:100]}, headers=H)
                print("pause notée sur le serveur :", r.status_code, flush=True)
        except Exception as e: print("pause non notée :", type(e).__name__, flush=True)


# 18/12/2026 (« Oui, corrige-les ») : les robots best-sellers lisaient ~20 pages par minute et Meta les arrêtait après 60 à 170 pages.
# Maintenant : une page à la fois, 14 à 20 s de pause (~3 par minute), 95 min au plus par passage (la suite au passage suivant).
PAUSE_ROBOT, DUREE_ROBOT, SANS_REPONSE_MAX, ZEROS_MAX = (14, 20), 95 * 60, 6, 12
VERROU, DEBUT, COMPTE = asyncio.Lock(), time.time(), {"pubs": 0, "zero": 0, "sansReponse": 0}
# Meta écrit le nombre de résultats dans la page : « 0 résultat » est une vraie réponse, une page sans ce nombre n'en est pas une.
ZERO = re.compile(r'"search_results_connection":\{"count":0[,}]')
PAGES_ZERO = set()
TEMOIN = "https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=US&q=dog%20bed&search_type=keyword_unordered&media_type=all"
_extraire = moteur.extraire


def _extraire_note(texte, vers):
    if ZERO.search(texte): PAGES_ZERO.add(id(vers))
    return _extraire(texte, vers)


moteur.extraire = _extraire_note


async def lire(url, brut):
    """Lecture d'une page de la bibliothèque. Rend True si Meta a vraiment répondu (des pubs, ou « 0 résultat »)."""
    if not ROBOT_ID: return await lire_avant(url, brut)
    async with VERROU:
        if ETAT["bloque"]: return False
        if time.time() - DEBUT > DUREE_ROBOT:
            print(f"temps du passage écoulé après {ETAT['pages']} pages : la suite au prochain passage", flush=True)
            ETAT["bloque"] = True; return False   # pas un blocage : aucune pause notée
        page = {}
        PAGES_ZERO.discard(id(page))
        await moteur.lire_page(url, page)
        ETAT["pages"] += 1
        if moteur.ETAT.get("signe"): await bloquer(moteur.ETAT["signe"]); return False
        zero = not page and id(page) in PAGES_ZERO
        PAGES_ZERO.discard(id(page))
        brut.update(page)
        COMPTE["pubs" if page else "zero" if zero else "sansReponse"] += 1
        await asyncio.sleep(random.uniform(*PAUSE_ROBOT))
        if page: ETAT["vides"] = ETAT["zeros"] = 0; return True
        if zero:
            ETAT["vides"], ETAT["zeros"] = 0, ETAT.get("zeros", 0) + 1
            if ETAT["zeros"] < ZEROS_MAX: return True
            # Beaucoup de « 0 résultat » de suite : un mot toujours présent dans les pubs dit si Meta répond encore.
            temoin = {}
            await moteur.lire_page(TEMOIN, temoin)
            ETAT["pages"] += 1
            await asyncio.sleep(random.uniform(*PAUSE_ROBOT))
            if temoin: ETAT["zeros"] = 0; return True
            await bloquer("0 résultat partout, même au mot témoin"); return False
        ETAT["vides"] += 1
        if ETAT["vides"] >= SANS_REPONSE_MAX: await bloquer(f"{ETAT['vides']} pages sans réponse de suite")
        return False


async def lire_avant(url, brut):
    """Lecture d'une page de la bibliothèque avec pauses ; si Meta renvoie des pages vides à la suite, pause 10 min puis arrêt propre."""
    if ETAT["bloque"]: return
    avant = len(brut)
    await moteur.lire_page(url, brut)
    ETAT["pages"] += 1
    # 17/12/2026 (robots Meta GitHub) : réponse 429 ou page de connexion / de contrôle vue par moteur.py = blocage certain.
    if ROBOT_ID and moteur.ETAT.get("signe"):
        await bloquer(moteur.ETAT["signe"]); return
    await asyncio.sleep(random.uniform(1.5, 3.5))
    if len(brut) > avant: ETAT["vides"] = 0; return
    ETAT["vides"] += 1
    if ETAT["vides"] >= 12 and ROBOT_ID:
        await bloquer(f"{ETAT['vides']} pages vides de suite"); return
    if ETAT["vides"] >= 12:
        if not ETAT["pause"]:
            print(f"Meta : {ETAT['vides']} pages vides de suite après {ETAT['pages']} pages, pause 10 min", flush=True)
            ETAT["pause"], ETAT["vides"] = True, 0
            await asyncio.sleep(600)
        else:
            print(f"Meta bloque toujours après {ETAT['pages']} pages : arrêt des lectures pour cette nuit", flush=True)
            ETAT["bloque"] = True
MOTS_TRAD = {}
JOURS_MIN = 21           # 15/12/2026 (« on est trop restreint ») : 21 jours au lieu de 30 ; le label Best-seller (30 j) est calculé côté app
# 14/12/2026 (« il faut voir 2-3 semaines, mais savoir si le produit a du succès ») : classement Tendance.
# Produit dont la pub tourne depuis 14 à 29 jours ET qui montre déjà du succès (5 pubs ou plus, 2 boutiques ou plus, ou 4 versions).
JOURS_TENDANCE, TENDANCE_PAR_NICHE = 7, 25   # 15/12/2026 : dès 7 jours, 25 par niche
PAR_NICHE = 40           # produits gardés par niche (15/12/2026 : 40 au lieu de 15)
# 13/12/2026 : un best-seller = pub de 30 jours ou plus ET (5 pubs actives ou plus sur le produit OU 3 boutiques ou plus qui le vendent).
MIN_PUBS, MIN_BOUTIQUES = 3, 2   # 15/12/2026 : base plus large
VERIF_PAR_NICHE = 15     # nouvelles boutiques dont on lit toutes les pubs, par niche et par passage (3 passages par jour)
VERIF_GARDE = 3 * 86400  # une boutique vérifiée n'est pas relue pendant 3 jours (mémoire gardée entre les passages)
FICHIER_VERIF = "verif_cache.json"
MEME_PRODUIT = 0.88      # ressemblance CLIP des photos à partir de laquelle deux boutiques vendent le même produit
EUROPE = ["FR", "DE", "ES", "IT"]
VIDES = set("products product new best sale official shop buy now the and for with of to in on by pro max plus".split())

URL, CLE = os.environ.get("SERVEUR_URL", "").rstrip("/"), os.environ.get("SERVEUR_CLE", "")
H = {"x-admin-cle": CLE, "user-agent": "notebook-runner"}
# 17/12/2026 (robots Meta GitHub) : plusieurs robots best-sellers en parallèle (bestus.yml, une machine GitHub chacun).
# TRANCHE = « k/N » : ce robot lit seulement les niches k, k+N, k+2N… (ordre alphabétique) : aucune niche lue par deux robots.
# ROBOT_ID (bestus-1, bestus-2…) : au premier blocage Meta, arrêt des lectures et pause de 2 h notée sur le serveur pour ce robot ;
# les passages suivants s'arrêtent tout de suite jusqu'à la fin de la pause, puis il reprend seul. Sans ROBOT_ID : comportement d'avant.
ROBOT_ID = os.environ.get("ROBOT_ID", "")
try:
    _k, _n = (int(x) for x in os.environ.get("TRANCHE", "0/1").split("/"))
except ValueError:
    _k, _n = 0, 1
TRANCHE = {n for i, n in enumerate(sorted(NICHES)) if i % max(_n, 1) == _k}
ANN_ROBOT = "&robot=" + ROBOT_ID if ROBOT_ID else ""


def slug_de(lien):
    m = re.search(r"/products/([^/?#]+)", urlparse(lien or "").path)
    return m.group(1).lower() if m else None


def creative(a):
    """Une pub pour la galerie « Ses créatives » : visuel, texte complet, titre, durée, produit."""
    return {"image": a.get("image"), "video": bool(a.get("video")), "texte": (a.get("texte") or "")[:600], "titre": (a.get("titre") or "")[:120],
            "jours": a.get("jours") or 0, "debut": a.get("debut"), "versions": a.get("versions") or 1, "bouton": a.get("bouton"),
            "lien": a.get("lien"), "lienMeta": a.get("lienMeta"), "id": a.get("id"), "videoUrl": a.get("videoUrl")}


def vues(l):
    """Pubs à montrer : moins de 3 mois, avec image. Même page Meta déjà lue, aucune requête de plus."""
    r = [x for x in l if x.get("image") and x.get("jours") is not None and x["jours"] <= 90]
    r.sort(key=lambda a: (a["jours"] < 30, not a.get("videoUrl"), -a["jours"]))
    return [{**creative(x), "pageId": x.get("pageId")} for x in r][:60]


def garder_pubs(liste, nouvelle):
    """Jusqu'à 6 pubs différentes (une par visuel), les plus anciennes d'abord."""
    if not nouvelle.get("image") or any(x["lienMeta"] == nouvelle.get("lienMeta") for x in liste): return liste
    liste.append(creative(nouvelle)); liste.sort(key=lambda x: -x["jours"]); return liste[:6]


def titre_pub(a):
    """Titre de la pub ; les pubs catalogue ({{product.name}}) prennent le nom de la fiche produit."""
    # Nom de la fiche produit d'abord (le titre de la pub est souvent un slogan : « My Shower Was a Dribble! »).
    t = nom_slug(slug_de(a.get("lien")) or "").title()
    if not t.strip():
        t = "" if "{{" in (a.get("titre") or "") else (a.get("titre") or "")
    return t[:120] or None


def nom_slug(slug):
    mots = [w for w in re.split(r"[^a-z]+", slug or "") if len(w) > 2 and w not in VIDES]
    return " ".join(mots[:6])


async def lire_niche(niche, mots, pays="US"):
    """Pubs US actives sur les mots de la niche (images et vidéos), gardées si elles tournent depuis JOURS_MIN jours."""
    brut = {}
    sem = asyncio.Semaphore(2)
    # 16/12/2026 (levier 2) : un mot dont la 1re page ne montre aucune boutique nouvelle ne coûte pas de 2e page (vidéos).
    def hotes(d): return {moteur.site_de(moteur.propre(a)) for a in d.values()} - {None}
    async def un_mot(m):
        base = f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={pays}&q={quote(m)}&search_type=keyword_unordered"
        a = {}
        async with sem: await lire(base + "&media_type=all", a)
        neuves = {h for h in hotes(a) if h.removeprefix("www.") not in CONNUES}
        if neuves and not ETAT["bloque"]:
            v = {}
            async with sem: await lire(base + "&media_type=video", v)
            neuves |= {h for h in hotes(v) if h.removeprefix("www.") not in CONNUES}
            a.update(v)
        if a: noter_mot(m, len(neuves))
        brut.update(a)
    await asyncio.gather(*(un_mot(m) for m in mots))
    pubs = [moteur.propre(a) for a in brut.values()]
    groupes = {}
    for a in pubs:
        site, slug = moteur.site_de(a), slug_de(a.get("lien"))
        if not site or not slug or (a["jours"] or 0) < JOURS_TENDANCE: continue
        g = groupes.setdefault(site + "|" + slug, {"cle": site + "|" + slug, "niche": niche, "site": site, "slug": slug,
                                                   "url": f"https://{site}/products/{slug}", "pays": pays, "pubs": []})
        g["pubs"].append(a)
    # Boutiques (pour Concurrents) : toute boutique dont une pub sur ces mots tourne depuis JOURS_MIN jours, produit de sa plus vieille pub.
    bout = {}
    for a in pubs:
        site = moteur.site_de(a)
        # Vraie boutique en ligne : la pub mène à une fiche produit (/products/), pas à une salle de sport, un formulaire ou WhatsApp.
        if not site or not slug_de(a.get("lien")) or (a["jours"] or 0) < JOURS_MIN or re.search(r"whatsapp|^lp\.|^go\.|^try\.", site): continue
        # Pas une boutique e-commerce de niche : services, salles de sport, pros, industrie, formations.
        if PAS_ECOM.search(" ".join(str(x or "") for x in (site, a.get("page"), a.get("titre"), a.get("lien")))): continue
        b = bout.setdefault(site, {"origine": "https://" + site, "niche": ANNUAIRE[niche], "pays": pays, "page": a["page"], "jours": 0, "nbPubs": 0})
        b["nbPubs"] += 1
        b["pubs"] = garder_pubs(b.get("pubs", []), a)
        if (a["jours"] or 0) > b["jours"]:
            b.update({"jours": a["jours"], "page": a["page"] or b["page"], "nom": nom_slug(slug_de(a["lien"])), "produit": {"titre": titre_pub(a), "image": a["image"], "url": a["lien"], "lienMeta": a["lienMeta"]}})
    out = []
    for g in groupes.values():
        l = sorted(g.pop("pubs"), key=lambda a: -(a["jours"] or 0))
        a0 = l[0]
        g.update({"page": a0["page"], "titrePub": titre_pub(a0), "texte": (a0["texte"] or "")[:300], "image": a0["image"], "video": any(a["video"] for a in l),
                  "jours": a0["jours"], "debut": a0["debut"], "nbPubs": len(l), "versions": max(a["versions"] for a in l),
                  "lienMeta": a0["lienMeta"], "videoUrl": a0.get("videoUrl"), "nom": nom_slug(g["slug"])})
        # Classement (Choix du service, à valider) : ancienneté de la plus vieille pub, puis nombre de pubs et de versions.
        g["score"] = round(g["jours"] * (1 + min(g["nbPubs"], 6) / 6) * (1 + min(g["versions"], 6) / 12))
        if g["image"] and g["nom"]: out.append(g)
    out.sort(key=lambda g: -g["score"])
    parSite, garde = {}, []
    for g in out:                      # 2 produits au plus par boutique (variété)
        parSite[g["site"]] = parSite.get(g["site"], 0) + 1
        if parSite[g["site"]] <= 2: garde.append(g)
    return garde, len(pubs), list(bout.values())


def traduire(noms):
    """16/12/2026 : une panne des modèles de traduction ne fait plus planter tout le passage (noms gardés en anglais)."""
    try: return _traduire(noms)
    except Exception as e:
        print("traduction impossible :", str(e)[:150], flush=True)
        return {n: {} for n in noms}


def _traduire(noms):
    """Nom du produit en français, allemand, espagnol et italien : modèles de traduction gratuits Opus-MT (Helsinki-NLP, licence CC BY 4.0),
    calculés sur la machine du robot (aucun service payant, aucun quota)."""
    from transformers import MarianMTModel, MarianTokenizer
    out = {n: {} for n in noms}
    if not noms: return out
    for code in ["fr", "de", "es", "it"]:
        nom_m = f"Helsinki-NLP/opus-mt-en-{code}"
        tok, mod = MarianTokenizer.from_pretrained(nom_m), MarianMTModel.from_pretrained(nom_m).eval()
        for k in range(0, len(noms), 32):
            lot = noms[k:k + 32]
            enc = tok(lot, return_tensors="pt", padding=True, truncation=True, max_length=32)
            gen = mod.generate(**enc, max_new_tokens=24, num_beams=2)
            for n, t in zip(lot, tok.batch_decode(gen, skip_special_tokens=True)):
                out[n][code] = re.sub(r"[^\w\s-]", " ", t).strip().lower()
    return out


async def en_europe(p, trad, vref):
    """Pubs actives en FR, DE, ES, IT sur le même produit : nom traduit dans la pub ET photo très proche (CLIP)."""
    res, sem = {}, asyncio.Semaphore(2)
    async def pays(code):
        q = (trad.get(code.lower()) or p["nom"]).strip()
        brut = {}
        async with sem:
            repondu = await lire(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={code}&q={quote(q)}&media_type=all&search_type=keyword_unordered", brut) is True
        racs = [r for r in (moteur.racines(q), moteur.racines(p["nom"])) if r]
        l = [moteur.propre(a) for a in brut.values()]
        l = [a for a in l if moteur.pertinente(a, racs) and a.get("image")][:12]
        meme, sites = 0, set()
        if l and vref is not None:
            imgs = await asyncio.gather(*(moteur.charger_image(a["image"]) for a in l))
            paires = [(a, x) for a, x in zip(l, imgs) if x is not None]
            if paires:
                sims = moteur.empreintes([x for _, x in paires]) @ vref
                meme = int((sims >= 0.86).sum())
                # 14/12/2026 : boutiques européennes distinctes qui vendent le même produit (Fenêtre Europe).
                sites = {(moteur.site_de(a) or "").removeprefix("www.") for (a, _), s_ in zip(paires, sims) if s_ >= 0.86} - {""}
        res[code] = {"repondu": repondu or bool(brut), "lues": len(brut), "surLeNom": len(l), "memeProduit": meme, "boutiques": sorted(sites)}
    await asyncio.gather(*(pays(c) for c in EUROPE))
    return res


async def annuaire(liste):
    """Pubs actives des boutiques de l'ancien annuaire (recherche de leur adresse dans la bibliothèque, tous pays)."""
    sem, out = asyncio.Semaphore(2), []
    async def une(b):
        brut = {}
        hote = urlparse(b["origine"]).hostname.removeprefix("www.")
        async with sem:
            repondu = await lire(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&q={quote(hote)}&media_type=all&search_type=keyword_unordered", brut)
        l = [a for a in (moteur.propre(x) for x in brut.values()) if (moteur.site_de(a) or "").removeprefix("www.") == hote]
        l.sort(key=lambda a: -(a["jours"] or 0))
        r = {"origine": b["origine"], "niche": b["niche"], "pays": b.get("pays") or "", "page": l[0]["page"] if l else None,
             "jours": (l[0]["jours"] or 0) if l else 0, "nbPubs": len(l), "lues": len(brut)}
        # Recherche vide ou Meta bloqué : on ne sait pas (-1), la boutique n'est PAS notée « sans pub ».
        if not (brut or repondu) or ETAT["bloque"]: r["nbPubs"] = -1 if not l else r["nbPubs"]
        # 16/12/2026 : vrai comptage (toutes ses pubs, tous pays) : le serveur le garde tel quel, même s'il baisse.
        else: r["exact"] = True
        if l: r["pubs"], r["vues"] = [creative(x) for x in l if x.get("image")][:6], vues(l)
        if l: r["produit"] = {"titre": titre_pub(l[0]), "image": l[0]["image"], "url": l[0]["lien"], "lienMeta": l[0]["lienMeta"]}
        out.append(r)
    await asyncio.gather(*(une(b) for b in liste))
    return out


async def marquer_rares(boutiques):
    """Bonus : le produit de la pub d'une boutique US n'a aucune pub en Europe (même nom traduit + photo très proche)."""
    us = {}
    for b in boutiques:
        if b["pays"] in ("US", "CA", "SG", "PH", "MY") and b.get("nom") and b.get("produit", {}).get("image"): us.setdefault(b["niche"], []).append(b)
    choix = [b for l in us.values() for b in sorted(l, key=lambda x: -x["jours"])[:RARES_PAR_NICHE]]
    trads = traduire(sorted({b["nom"] for b in choix}))
    for b in choix:
        if ETAT["bloque"]: break
        img = await moteur.charger_image(b["produit"]["image"])
        vref = moteur.empreintes([img])[0] if img is not None else None
        eu = await en_europe({"nom": b["nom"]}, trads.get(b["nom"]) or {}, vref)
        # 18/12/2026 : « aucune pub en Europe » seulement si Meta a répondu dans les 4 pays (avant : noté aussi quand rien n'avait pu être lu).
        if any(v["memeProduit"] for v in eu.values()): b["produit"]["absentEurope"] = False
        elif all(v["repondu"] for v in eu.values()): b["produit"]["absentEurope"] = True
    print(f"rares : {sum(1 for b in choix if b['produit'].get('absentEurope'))} sur {len(choix)} sans pub en Europe", flush=True)


async def remplacer(verifiees, boutiques):
    """Chaque boutique masquée (sans pub) d'une niche est remplacée par une boutique trouvée dans les pubs Meta."""
    manques = {}
    if URL and CLE and os.environ.get("ENVOYER"):
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                await c.post(URL + "/api/admin/bestus/rendre", json={"niches": [], "produits": [], "boutiques": verifiees}, headers=H)
                manques = (await c.get(URL + "/api/admin/bestus/annuaire?n=0", headers=H)).json().get("manques") or {}
        except Exception: manques = {}
    else:  # essai : manque = boutiques masquées de ce passage
        for b in verifiees:
            if b["nbPubs"] == 0: manques[b["niche"]] = manques.get(b["niche"], 0) + 1
    deja = {b["origine"] for b in boutiques} | {b["origine"] for b in verifiees}
    for niche_a, b in list(manques.items()): manques[niche_a] = b - sum(1 for x in boutiques if x["niche"] == niche_a)
    robot = {v: k for k, v in ANNUAIRE.items() if k != "sommeil"}
    plus = []
    for niche_a, manque in manques.items():
        if manque <= 0 or niche_a not in PLUS or ETAT["bloque"] or robot.get(niche_a) not in TRANCHE: continue
        manque = min(manque, 15)  # au plus 15 remplaçantes par niche et par nuit (le reste les nuits suivantes)
        trouve = 0
        for us, fr in PLUS[niche_a]:
            if trouve >= manque: break
            for mot, pays in ((us, "US"), (fr, "FR"), (us, "GB")):
                _, _, bts = await lire_niche(robot[niche_a], [mot], pays)
                bts = await filtrer_boutiques(robot[niche_a], bts)
                for b in bts:
                    if b["origine"] not in deja and trouve < manque:
                        deja.add(b["origine"]); plus.append(b); trouve += 1
        print(f"remplacement {niche_a:16} à remplacer {manque:3}  trouvées {trouve:3}", flush=True)
    return plus


# ---------- 13/12/2026 : chaque produit dans sa niche (photo + titre, CLIP) ----------
ETIQUETTES = {
    "maison": ["a home gadget", "a household cleaning tool", "a home storage organizer", "a lamp", "home decor"],
    "cuisine": ["a kitchen gadget", "a kitchen utensil", "a cooking appliance", "cookware"],
    "animaux": ["a dog accessory", "a cat toy", "a pet product", "a dog", "a cat"],
    "beaute": ["a beauty device", "a hair styling tool", "a skincare product", "makeup"],
    "sport": ["fitness equipment", "a home workout tool", "a yoga mat", "a massage gun"],
    "voiture": ["a car accessory", "a car interior", "a car cleaning tool"],
    "bebe": ["a baby product", "a baby toy", "a stroller", "a baby"],
    "gadgets": ["a tech gadget", "a phone accessory", "a smart device", "an electronic gadget"],
    "bureau": ["a desk accessory", "a gaming setup", "an office chair", "a computer accessory"],
    "jardin": ["a garden tool", "an outdoor solar light", "plants in a garden", "a backyard patio", "a pool accessory"],
    "sommeil": ["a pillow", "bedding", "a sleep mask", "a bed"],
    "mode": ["a t-shirt", "clothing", "a handbag", "jewelry", "a wristwatch", "sunglasses", "shoes"],
    "hors": ["a book", "a plate of food", "a supplement bottle", "medicine pills"],
}
VOISINES = {"maison": {"cuisine", "sommeil", "jardin", "gadgets"}, "sommeil": {"maison"}, "cuisine": {"maison"}, "jardin": {"maison"},
            "gadgets": {"maison", "bureau", "voiture"}, "bureau": {"gadgets"}, "sport": {"beaute"}, "beaute": {"sport"}, "bebe": {"maison"},
            "voiture": {"gadgets"}, "animaux": set(), "mode": set()}
_LAB = {}


def textes_emb(l):
    import torch
    with torch.no_grad():
        v = moteur.MODELE.get_text_features(**moteur.PROC(text=l, return_tensors="pt", padding=True, truncation=True))
    v = v / v.norm(dim=-1, keepdim=True)
    return v.numpy()


def scores_niches(vimg, titre):
    if not _LAB:
        noms, phrases = [], []
        for k, l in ETIQUETTES.items():
            for x in l: noms.append(k); phrases.append("a photo of " + x)
        _LAB["noms"], _LAB["v"] = noms, textes_emb(phrases)
    s = vimg @ _LAB["v"].T
    if titre: s = 0.6 * s + 0.4 * (textes_emb([str(titre)[:70]])[0] @ _LAB["v"].T)
    best = {}
    for k, x in zip(_LAB["noms"], s): best[k] = max(best.get(k, -9.0), float(x))
    return best


def dans_niche(best, niche):
    top = max(best, key=best.get)
    if top == niche: return True
    if top == "hors" or (top == "mode" and niche != "mode"): return False
    # Niche voisine acceptée seulement si le produit colle presque autant à sa propre niche (pas de vin dans Jardin).
    return top in VOISINES.get(niche, set()) and best[niche] >= best[top] - 0.015


async def filtrer_boutiques(n, bts):
    """Boutiques gardées dans la niche seulement si le produit de leur pub est bien de cette niche."""
    imgs = await asyncio.gather(*(moteur.charger_image((b.get("produit") or {}).get("image") or "") for b in bts))
    out, hors = [], 0
    for b, im in zip(bts, imgs):
        if im is None: out.append(b); continue
        if dans_niche(scores_niches(moteur.empreintes([im])[0], (b.get("produit") or {}).get("titre")), n): out.append(b)
        else: hors += 1
    if hors: print(f"{n:10} boutiques hors niche écartées : {hors}", flush=True)
    return out


def depuis_memoire(hote):
    """Pubs d'une boutique vérifiée lors d'un passage précédent (moins de 3 jours), âge des pubs mis à jour."""
    m = MEMOIRE.get(hote)
    if not m: return None
    plus = int((time.time() - m["t"]) // 86400)
    return [{"lien": f"https://{hote}/products/{x['slug']}", "jours": (x.get("jours") or 0) + plus, "versions": x.get("versions") or 1} for x in m["pubs"]]


async def pubs_boutique(hote, cache, sem):
    """Toutes les pubs actives d'une boutique (recherche de son adresse, tous pays). None si illisible."""
    if hote in cache: return cache[hote]
    brut = {}
    async with sem:
        await lire(f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&q={quote(hote)}&media_type=all&search_type=keyword_unordered", brut)
    cache[hote] = [a for a in (moteur.propre(x) for x in brut.values()) if (moteur.site_de(a) or "").removeprefix("www.") == hote] if brut else None
    if cache[hote] is not None:
        MEMOIRE[hote] = {"t": time.time(), "pubs": [{"slug": slug_de(a.get("lien")), "jours": a.get("jours") or 0, "versions": a.get("versions") or 1}
                                                    for a in cache[hote] if slug_de(a.get("lien"))]}
    return cache[hote]


async def finaliser(n, prods, cache):
    """Règle best-seller : niche vérifiée, vrai nombre de pubs, nombre de boutiques sur le même produit, classement."""
    st = {"candidats": len(prods), "horsNiche": 0, "verifiees": 0, "retenus": 0}
    if not prods: return [], st
    imgs = await asyncio.gather(*(moteur.charger_image(g["image"]) for g in prods))
    ok = [(g, im) for g, im in zip(prods, imgs) if im is not None]
    if not ok: return [], st
    V = moteur.empreintes([im for _, im in ok])
    garde, vecs = [], []
    for (g, _), v in zip(ok, V):
        if dans_niche(scores_niches(v, g.get("titrePub") or g.get("nom")), n): garde.append(g); vecs.append(v)
        else: st["horsNiche"] += 1
    if not garde: return [], st
    M = np.array(vecs) @ np.array(vecs).T
    for i, g in enumerate(garde):
        sites = {garde[j]["site"] for j in range(len(garde)) if M[i, j] >= MEME_PRODUIT}
        g["nbBoutiques"], g["autresBoutiques"] = len(sites), sorted(sites - {g["site"]})[:8]
        g["_i"] = i
    garde.sort(key=lambda g: -g["score"])
    tous = list(dict.fromkeys(g["site"].removeprefix("www.") for g in garde))
    for h in tous:                                   # déjà vérifiées lors d'un passage précédent : pas de nouvelle lecture
        if h not in cache and h in MEMOIRE: cache[h] = depuis_memoire(h)
    a_lire = [h for h in tous if h not in cache][:VERIF_PAR_NICHE]
    sem = asyncio.Semaphore(2)
    await asyncio.gather(*(pubs_boutique(h, cache, sem) for h in a_lire))
    st["lues"], st["memoire"] = len(a_lire), sum(1 for h in tous if h in MEMOIRE) - len(a_lire)
    for g in garde:
        l = cache.get(g["site"].removeprefix("www."))
        if l is None: continue
        st["verifiees"] += 1
        mien = [a for a in l if slug_de(a.get("lien")) == g["slug"]]
        g["verifie"] = True
        if mien:
            g["nbPubs"] = max(g["nbPubs"], len(mien))
            g["versions"] = max([g["versions"]] + [a.get("versions") or 1 for a in mien])
            g["jours"] = max([g["jours"]] + [a.get("jours") or 0 for a in mien])
            g["nouvelles7j"] = sum(1 for a in mien if (a.get("jours") or 0) <= 7)
        g["pubsBoutique"] = len(l)
    retenus = [g for g in garde if (g["jours"] or 0) >= JOURS_MIN and (g["nbPubs"] >= MIN_PUBS or g["nbBoutiques"] >= MIN_BOUTIQUES)]
    for g in retenus:
        g["score"] = round(g["jours"] * (1 + min(g["nbPubs"], 10) / 10) * (1 + min(g["nbBoutiques"], 5) / 5)
                           * (1 + min(g.get("nouvelles7j", 0), 5) / 10) * (1 + min(g["versions"], 6) / 12))
    retenus.sort(key=lambda g: -g["score"])
    fin, parSite, pris = [], {}, []
    for g in retenus:
        if any(M[g["_i"], j] >= MEME_PRODUIT for j in pris): continue   # un même produit vendu par plusieurs boutiques : une seule carte
        parSite[g["site"]] = parSite.get(g["site"], 0) + 1
        if parSite[g["site"]] > 2: continue
        fin.append(g); pris.append(g["_i"])
        if len(fin) >= PAR_NICHE: break
    # Tendance : 14 à 29 jours, succès déjà visible ; classé par vitesse (pubs, boutiques et versions rapportées à l'âge).
    dem, vus = [], {x["site"] for x in fin}
    for g in garde:
        j = g["jours"] or 0
        if not (JOURS_TENDANCE <= j < JOURS_MIN) or g["site"] in vus: continue
        if not (g["nbPubs"] >= 3 or (g.get("nbBoutiques") or 1) >= 2 or (g.get("versions") or 1) >= 3): continue
        g["demarre"] = True
        g["vitesse"] = round((g["nbPubs"] + 3 * ((g.get("nbBoutiques") or 1) - 1) + (g.get("versions") or 1) / 2 + 2 * g.get("nouvelles7j", 0)) / max(j, 1) * 7, 2)
        g["score"] = round(g["vitesse"] * 100)
        dem.append(g); vus.add(g["site"])
    dem.sort(key=lambda g: -g["vitesse"])
    fin += dem[:TENDANCE_PAR_NICHE]
    for g in garde: g.pop("_i", None)
    st["retenus"], st["tendance"] = len(fin), len(dem[:TENDANCE_PAR_NICHE])
    return fin, st


async def main():
    niches = [n for n in (sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else NICHES) if n in NICHES and n in TRANCHE]
    # 17/12/2026 (robots Meta GitHub) : robot en pause après un blocage : rien à lire avant la fin de la pause (sortie propre).
    if ROBOT_ID and URL and CLE:
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                p = (await c.get(URL + "/api/admin/bestus/meta-pause?robot=" + ROBOT_ID, headers=H)).json()
            if p.get("pause"):
                print(f"{ROBOT_ID} en pause jusqu'à {time.strftime('%d/%m %H:%M UTC', time.gmtime(p['pause'] / 1000))} ({p.get('raison')}) : rien à faire", flush=True)
                json.dump({"cree": int(time.time() * 1000), "pause": p["pause"]}, open("bestus.json", "w", encoding="utf-8"))
                return
        except Exception as e: print("état de pause non lu :", type(e).__name__, flush=True)
    print(f"tranche {_k}/{_n} : {', '.join(sorted(TRANCHE))}", flush=True)
    await moteur.demarrer()
    if os.environ.get("SEULEMENT_ANNUAIRE"):  # vérification de l'annuaire seule (toutes les 4 h, rythme lent)
        async with httpx.AsyncClient(timeout=60) as c:
            liste = (await c.get(URL + "/api/admin/bestus/annuaire?n=" + os.environ.get("ANNUAIRE_N", "120") + ANN_ROBOT, headers=H)).json().get("boutiques") or []
        v = await annuaire(liste)
        print(f"annuaire : {len(v)} vérifiées, {sum(1 for b in v if b['nbPubs'] > 0)} avec pubs, {sum(1 for b in v if b['nbPubs'] == 0)} sans pub, "
              f"{sum(1 for b in v if b['nbPubs'] < 0)} pas lisibles", flush=True)
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(URL + "/api/admin/bestus/rendre", json={"niches": [], "produits": [], "boutiques": v}, headers=H)
            print("envoi serveur :", r.status_code, flush=True)
        return
    t0, tout, resume = time.time(), [], {}
    boutiques = []
    # Mots des niches traduits en allemand, espagnol, italien (Opus-MT, gratuit) pour lire les pubs de ces pays.
    noms = sorted({m for n in niches for m in NICHES[n][:2]})
    tr = traduire(noms)
    for pays, code in (("DE", "de"), ("ES", "es"), ("IT", "it")):
        MOTS_TRAD[pays] = {n: [tr.get(m, {}).get(code) or m for m in NICHES[n][:2]] for n in niches}
    # 13/12/2026 : Meta bloque après ~225 pages ; les niches lues depuis le plus longtemps passent en premier (avant : toujours le même ordre,
    # les 6 dernières niches n'étaient jamais lues). Ordre gardé dans la mémoire (clé « _ordre »).
    ordre = MEMOIRE.get("_ordre", {}).get("niches", {})
    niches.sort(key=lambda n: ordre.get(n, 0))
    # 14/12/2026 (plan zéro attente) : les recherches des membres que la base connaît mal sont lues en premier,
    # dans leur niche (mot anglais en tête des mots de la niche, niche lue d'abord).
    demandes, prioritaires, prises = [], [], []
    if URL and CLE and os.environ.get("ENVOYER"):
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                demandes = (await c.get(URL + "/api/admin/recherche/demandes?n=4", headers=H)).json().get("demandes") or []
        except Exception: demandes = []
    inverse = {v: k for k, v in ANNUAIRE.items() if k != "sommeil"}
    for d in demandes:
        mot = (d.get("en") or d.get("terme") or "").strip()
        n = d.get("niche"); n = n if n in NICHES else inverse.get(n)
        if not n:   # niche devinée sur les mots
            n = next((k for k, l in NICHES.items() if any(w in mot for x in l for w in x.split() if len(w) > 3)), None)
        if not mot or not n:
            if _k == 0: prises.append(d)
            continue
        if n not in niches: continue
        prises.append(d)
        NICHES[n] = [mot] + [m for m in NICHES[n] if m != mot][:3]
        if n not in prioritaires: prioritaires.append(n)
        print("recherche membre :", mot, "->", n, flush=True)
    niches.sort(key=lambda n: (0 if n in prioritaires else 1, ordre.get(n, 0)))
    if URL and CLE:
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                CONNUES.update((await c.get(URL + "/api/admin/bestus/connues", headers=H)).json().get("hotes") or [])
        except Exception as e: print("connues :", e, flush=True)
    choisir_mots()
    print(f"{len(CONNUES)} boutiques déjà connues ; mots : " + " | ".join(f"{n}: {', '.join(NICHES[n])}" for n in niches if n in NICHES), flush=True)
    print("ordre :", ", ".join(niches), flush=True)
    for n in niches:
        if ETAT["bloque"]: print(n.ljust(10), "pas lue (Meta bloque) : passera en premier la prochaine fois", flush=True); continue
        prods, lues, bts = await lire_niche(n, NICHES[n], "US")
        vus, parpays = {b["origine"] for b in bts}, {"US": len(bts)}
        for pays in PAYS_SCAN:
            mots = NICHES_FR.get(n) if pays == "FR" else (MOTS_TRAD.get(pays, {}).get(n) if pays in MOTS_TRAD else NICHES[n][:2])
            if not mots: continue
            p2, l2, b2 = await lire_niche(n, mots, pays)
            prods += p2
            b2 = [b for b in b2 if b["origine"] not in vus]; vus |= {b["origine"] for b in b2}
            lues += l2; bts += b2; parpays[pays] = len(b2)
        uniq = {}
        for g in prods:
            u = uniq.get(g["cle"])
            if not u or g["score"] > u["score"]: uniq[g["cle"]] = g
        prods, st = await finaliser(n, list(uniq.values()), CACHE_BOUT)
        bts = await filtrer_boutiques(n, bts)
        if lues > 0 and not ETAT["bloque"]:
            MEMOIRE["_ordre"] = {"t": time.time(), "niches": {**MEMOIRE.get("_ordre", {}).get("niches", {}), n: time.time()}}
            sauver_memoire()
        resume[n] = {"pubsLues": lues, "produits": len(prods), "boutiques": len(bts), "parPays": parpays, **st}
        tout += prods; boutiques += bts
        print(f"{n:10} pubs lues {lues:5}  produits {len(prods):3}  boutiques {len(bts):3} {parpays} {st}", flush=True)
    sauver_memoire()
    if prises and URL and CLE:
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                await c.post(URL + "/api/admin/recherche/traitees", json={"termes": [d["terme"] for d in prises]}, headers=H)
        except Exception: pass
    # Ancien annuaire : 200 boutiques par nuit, les moins récemment vérifiées d'abord (liste donnée par le serveur).
    liste = []
    if URL and CLE and os.environ.get("ENVOYER") and not (ROBOT_ID and ETAT["bloque"]):   # 17/12/2026 : rien à vérifier après un blocage
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                liste = (await c.get(URL + "/api/admin/bestus/annuaire?n=" + os.environ.get("ANNUAIRE_N", "200") + ANN_ROBOT, headers=H)).json().get("boutiques") or []
        except Exception: liste = []
    elif os.environ.get("ANNUAIRE_ESSAI") and os.path.exists(os.environ["ANNUAIRE_ESSAI"]):
        liste = json.load(open(os.environ["ANNUAIRE_ESSAI"], encoding="utf-8"))
    verifiees = await annuaire(liste) if liste else []
    print(f"annuaire : {len(verifiees)} boutiques vérifiées, {sum(1 for b in verifiees if b['nbPubs'])} avec des pubs actives", flush=True)
    boutiques += await remplacer(verifiees, boutiques)
    await marquer_rares(boutiques)
    # 14/12/2026 : Meta bloque après ~230 pages, la vérification Europe (en dernier) ne lisait jamais rien et marquait tout
    # « absent d'Europe ». Elle est faite par son propre robot (europe.py, passages séparés) ; ici, on ne conclut plus rien.
    if os.environ.get("SANS_EUROPE", "1") == "1":
        for p in tout: p["europe"], p["absentEurope"] = None, None
    else:
        trads = traduire(sorted({p["nom"] for p in tout}))
        for p in tout:
            if p.get("pays") in EUROPE: p["europe"], p["absentEurope"] = {}, None; continue   # produit déjà vendu en Europe
            img = await moteur.charger_image(p["image"])
            vref = moteur.empreintes([img])[0] if img is not None else None
            p["europe"] = await en_europe(p, trads.get(p["nom"]) or {}, vref)
            p["absentEurope"] = all(v["memeProduit"] == 0 for v in p["europe"].values())
    json.dump({"cree": int(time.time() * 1000), "niches": resume, "produits": tout, "boutiques": boutiques, "annuaire": verifiees, "temps": round(time.time() - t0)}, open("bestus.json", "w", encoding="utf-8"), ensure_ascii=False)
    if ROBOT_ID: print(f"pages Meta : {ETAT['pages']} ({COMPTE['pubs']} avec pubs, {COMPTE['zero']} à 0 résultat, {COMPTE['sansReponse']} sans réponse)", flush=True)
    print(f"fini : {len(tout)} produits, {sum(1 for p in tout if p.get('absentEurope'))} sans pub en Europe, {round(time.time() - t0)} s", flush=True)
    if URL and CLE and os.environ.get("ENVOYER"):
        async with httpx.AsyncClient(timeout=60) as c:
            # 14/12/2026 : si Cloudflare refuse (limite du jour, 429), on réessaie toutes les 10 min pendant 2 h au lieu de perdre le passage.
            for essai in range(13):
                try: r = await c.post(URL + "/api/admin/bestus/rendre", json={"niches": list(resume), "produits": tout, "boutiques": boutiques + verifiees}, headers=H); code = r.status_code
                except Exception as e: code = type(e).__name__
                print("envoi serveur :", code, flush=True)
                if code == 200 or essai == 12: break
                await asyncio.sleep(600)
            # 14/12/2026 : fournisseurs des best-sellers préparés à l'avance par les robots résidents (clic du membre immédiat).
            try: print("fournisseurs à préparer (continu) :", (await c.post(URL + "/api/admin/fourn/preparer", json={}, headers=H)).json().get("ajoutes"), flush=True)
            except Exception as e: print("préparation fournisseurs :", type(e).__name__, flush=True)

if __name__ == "__main__":
    asyncio.run(main())
