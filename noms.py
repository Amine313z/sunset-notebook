"""Autres noms du produit pour chercher ses pubs (13/12/2026), 100 % sur le robot, gratuit et sans quota.
- Texte : Qwen2.5-1.5B-Instruct (Apache 2.0) corrige la faute, donne le nom anglais et un synonyme.
- Photo : Qwen2-VL-2B-Instruct (Apache 2.0) dit quel produit est sur la photo (nom court, français et anglais)."""
import base64, io, json, re, time
_M = {}
LANGUES = {"FR": "français", "BE": "français", "CH": "français", "CA": "français", "DE": "allemand", "ES": "espagnol", "IT": "italien", "NL": "néerlandais", "US": "anglais", "GB": "anglais", "AU": "anglais"}

def _json(t):
    m = re.search(r"\{[\s\S]*?\}", t or "")
    try: return json.loads(m.group(0)) if m else {}
    except Exception: return {}

def _propres(l, q):
    out, vus = [], {q.lower().strip()}
    for v in l:
        v = re.sub(r"[\"<>{}]", "", str(v or "")).strip().lower()[:50]
        if 3 <= len(v) and v not in vus: vus.add(v); out.append(v)
    return out

def par_texte(q, pays="FR"):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    nom = "Qwen/Qwen2.5-1.5B-Instruct"
    if nom not in _M: _M[nom] = (AutoTokenizer.from_pretrained(nom), AutoModelForCausalLM.from_pretrained(nom, torch_dtype=torch.float32).eval())
    tok, mod = _M[nom]; langue = LANGUES.get(pays, "français")
    msg = [{"role": "system", "content": "Tu aides à chercher un produit e-commerce dans la bibliothèque de pubs Meta. Réponds seulement en JSON."},
           {"role": "user", "content": f"Produit tapé par un client (peut contenir une faute) : « {q} ».\nDonne {{\"corrige\": nom du produit en {langue} sans faute, \"anglais\": nom courant en anglais, \"synonyme\": autre nom courant en {langue}}}. 2 à 4 mots chacun, sans marque."}]
    x = tok.apply_chat_template(msg, add_generation_prompt=True, return_tensors="pt")
    with torch.no_grad(): out = mod.generate(x, max_new_tokens=60, do_sample=False)
    j = _json(tok.decode(out[0][x.shape[1]:], skip_special_tokens=True))
    return _propres([j.get("corrige"), j.get("anglais"), j.get("synonyme")], q)

def par_photo(image, pays="FR"):
    """image = data:image/...;base64,... → noms du produit vu sur la photo."""
    import torch
    from PIL import Image
    from transformers import AutoProcessor, Qwen2VLForConditionalGeneration
    nom = "Qwen/Qwen2-VL-2B-Instruct"
    if nom not in _M: _M[nom] = (AutoProcessor.from_pretrained(nom, min_pixels=128*28*28, max_pixels=256*28*28), Qwen2VLForConditionalGeneration.from_pretrained(nom, torch_dtype=torch.float32).eval())
    pro, mod = _M[nom]; langue = LANGUES.get(pays, "français")
    img = Image.open(io.BytesIO(base64.b64decode(image.split(",", 1)[1]))).convert("RGB")
    msg = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": f"Quel produit e-commerce est sur cette photo ? Réponds seulement en JSON : {{\"nom\": nom courant du produit en {langue}, \"anglais\": nom courant en anglais}}. 2 à 4 mots, sans marque."}]}]
    texte = pro.apply_chat_template(msg, add_generation_prompt=True)
    x = pro(text=[texte], images=[img], return_tensors="pt")
    with torch.no_grad(): out = mod.generate(**x, max_new_tokens=40, do_sample=False)
    j = _json(pro.batch_decode(out[:, x["input_ids"].shape[1]:], skip_special_tokens=True)[0])
    return _propres([j.get("nom"), j.get("anglais")], "")

HL = {"FR": "fr", "BE": "fr", "CH": "fr", "CA": "fr", "DE": "de", "ES": "es", "IT": "it", "NL": "nl"}
def suggestions(q, pays="FR"):
    """Suggestions de recherche publiques de Google (une demande, corrige les fautes de frappe)."""
    import urllib.request, urllib.parse
    hl = HL.get(pays, "en")
    u = "https://suggestqueries.google.com/complete/search?client=firefox&hl=" + hl + "&q=" + urllib.parse.quote(q)
    raw = urllib.request.urlopen(urllib.request.Request(u, headers={"user-agent": "Mozilla/5.0"}), timeout=8).read()
    try: l = json.loads(raw.decode("utf-8"))[1]
    except UnicodeDecodeError: l = json.loads(raw.decode("latin-1"))[1]
    pas = re.compile(r"\b(amazon|ikea|gifi|decathlon|pharmacie|avis|action|lidl|leclerc|carrefour|aliexpress|temu|shein|prix|pas cher|leroy|castorama|darty|fnac|cdiscount|auchan|intermarche|boulanger|primark|zara|walmart|target|ebay|wish|reddit|youtube|tiktok|notice|comment|mode d.emploi|danger|test|meilleure?s?|best|top|avis|review|reviews|pas cher|cheap|que choisir|forum|reddit|chirurgie|operation|opération|kiné|kine|médecin|medecin|definition|définition)\b")
    return [str(x).lower() for x in l if not pas.search(str(x).lower())]

def meilleure_suggestion(q, l):
    """La suggestion la plus courte qui reprend tous les mots (corrigés) : « coorecteur de posture » → « correcteur de posture »."""
    import difflib
    mots = [w for w in re.findall(r"\w+", q.lower()) if len(w) > 2]
    def proche(s):
        ws = re.findall(r"\w+", s)
        return all(any(difflib.SequenceMatcher(None, m, w).ratio() >= 0.75 for w in ws) for m in mots)
    bons = [s for s in l if proche(s)]
    return min(bons, key=len) if bons else None

def traduire_google(t, source="fr"):
    """Traduction publique gratuite de Google (« oignon » → « bunion », là où Opus-MT donne « onion »)."""
    import urllib.request, urllib.parse
    u = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=" + source + "&tl=en&dt=t&q=" + urllib.parse.quote(t)
    r = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"user-agent": "Mozilla/5.0"}), timeout=8).read())
    return "".join(x[0] for x in r[0] if x and x[0]).strip().strip(".").lower()

def traduire_en(t, pays="FR"):
    code = {"DE": "de", "ES": "es", "IT": "it", "NL": "nl"}.get(pays, "fr")
    try:
        g = traduire_google(t, code)
        if g: return g
    except Exception as e:
        print("traduction google :", type(e).__name__, flush=True)
    return traduire_opus(t, pays)

def traduire_opus(t, pays="FR"):
    import torch
    from transformers import MarianMTModel, MarianTokenizer
    code = {"DE": "de", "ES": "es", "IT": "it", "NL": "nl"}.get(pays, "fr"); nom = f"Helsinki-NLP/opus-mt-{code}-en"
    if nom not in _M: _M[nom] = (MarianTokenizer.from_pretrained(nom), MarianMTModel.from_pretrained(nom).eval())
    tok, mod = _M[nom]
    with torch.no_grad(): out = mod.generate(**tok([t], return_tensors="pt", truncation=True), max_new_tokens=16)
    return tok.decode(out[0], skip_special_tokens=True).strip().strip(".").lower()

def autres_noms(q, pays="FR", image=None, en=None):
    """Nom corrigé (suggestions Google) + nom anglais (Opus-MT) + une 2e suggestion proche. Gratuit, rapide, sans quota."""
    noms, base = [], q
    try:
        l = suggestions(q, "FR" if pays in ("US", "GB", "CA", "AU", "ALL") else pays); c = meilleure_suggestion(q, l)
        if c: noms.append(c); base = c
        autre = [s for s in l if s != c and meilleure_suggestion(base, [s])]
        if autre: noms.append(min(autre, key=len))
    except Exception as e: print("noms suggestions :", type(e).__name__, flush=True)
    # Toujours le nom anglais (le membre tape en français même quand il cherche aux USA) ; un texte déjà anglais revient identique et est écarté.
    if True:
        try:
            en = en or traduire_en(base, pays); noms.insert(1 if noms else 0, en)   # en : traduit par le serveur Monark (Google ne répond pas toujours au robot)
            # Le nom que les Américains tapent vraiment (suggestions Google en anglais), s'il diffère.
            try:
                w = en.split(); essais = [en] + ([w[0] + " " + w[-1]] if len(w) >= 3 else [])
                for e_ in essais:
                    l_en = suggestions(e_, "US"); c_en = min([x for x in l_en if meilleure_suggestion(e_, [x])] or [None], key=lambda x: len(x or "z" * 99))
                    if c_en and c_en != en: noms.insert(2, c_en); break
            except Exception: pass
        except Exception as e: print("noms traduction :", type(e).__name__, flush=True)
    return _propres(noms, q)[:3]

def autres_noms_ia(q, pays="FR", image=None):
    noms = []
    if image:
        try: noms += par_photo(image, pays)
        except Exception as e: print("noms photo :", type(e).__name__, flush=True)
    try: noms += par_texte(q, pays)
    except Exception as e: print("noms texte :", type(e).__name__, flush=True)
    return _propres(noms, q)[:3]

if __name__ == "__main__":
    import sys, urllib.request
    for q in ["coorecteur de posture", "brosse anti-poils", "lampe couché de soleil", "bouteil isotherme", "tapis de yoga", "gourde isotherme", "masseur cervical", "ceinture abdo electrique"]:
        t = time.time(); print(q, "->", autres_noms(q), f"{time.time()-t:.1f} s", flush=True)

