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

def autres_noms(q, pays="FR", image=None):
    noms = []
    if image:
        try: noms += par_photo(image, pays)
        except Exception as e: print("noms photo :", type(e).__name__, flush=True)
    try: noms += par_texte(q, pays)
    except Exception as e: print("noms texte :", type(e).__name__, flush=True)
    return _propres(noms, q)[:3]

if __name__ == "__main__":
    import sys, urllib.request
    for q in ["coorecteur de posture", "brosse anti-poils", "lampe couché de soleil", "bouteil isotherme", "tapis de yoga"]:
        t = time.time(); print(q, "->", autres_noms(q), f"{time.time()-t:.1f} s", flush=True)
    raw = urllib.request.urlopen(urllib.request.Request("https://boutiqueeur.com/products/pet-brush-1.js", headers={"user-agent": "Mozilla/5.0"})).read()
    src = json.loads(raw)["featured_image"]; src = ("https:" + src) if src.startswith("//") else src
    b = urllib.request.urlopen(urllib.request.Request(src + "&width=500", headers={"user-agent": "Mozilla/5.0"})).read()
    t = time.time(); print("photo brosse ->", autres_noms("produit", "FR", "data:image/jpeg;base64," + base64.b64encode(b).decode()), f"{time.time()-t:.1f} s", flush=True)
