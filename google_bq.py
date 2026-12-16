"""Onglet Google Ads de Monark (15/12/2026, demande d'Amine) : petites boutiques qui démarrent fort sur Google.
Source : jeu de données officiel de Google (Ads Transparency Center) dans BigQuery, rien n'est lu sur le site de Google.
Une lecture coûte environ 50 Go du quota gratuit (1 To par mois) : un passage tous les 2 jours.
Utilisation : python google_bq.py [fichier.json déjà lu] (ENVOYER=1 : envoi au serveur Monark)
"""
import json, os, re, sys, urllib.request

# Pas des boutiques : agences, jeux et applis, studios (reconnus au nom). Liste à compléter au fil des relevés.
PAS_BOUTIQUE = re.compile(r"media|agenc|digital|marketing|advert|werbung|consult|entertainment|game|gaming|studio|software|technolog|"
                          r"solutions|solucoes|soluções|interactive|\bapps?\b|making science|trakken|performance|clickbridge|\bads\b|科技|网络|游戏|"
                          r"publicidad|publicidade|havas|publicis|dentsu|omnicom|groupm|negocios|data\.rocks|communication|holding|invest|bank|insurance|versicherung|university|school|academy", re.I)

THEMES = {  # thème Google -> niche Monark (mêmes clés que l'onglet)
    "Home & Garden": "maison", "Apparel": "mode-accessoires", "Apparel & Accessories": "mode-accessoires",
    "Beauty & Personal Care": "beaute-outils", "Health & Beauty": "beaute-outils", "Sports & Fitness": "sport-fitness",
    "Autos & Vehicles": "voiture", "Computers & Consumer Electronics": "gadgets-tech", "Electronics": "gadgets-tech",
    "Pets & Animals": "animaux", "Occasions & Gifts": "maison", "Shopping": "", "Commercial": "",
}
# 16/12/2026 (Amine) : États-Unis, Canada et Europe seulement.
PAYS = ["US", "CA", "GB", "IE", "FR", "BE", "LU", "NL", "DE", "AT", "CH", "IT", "ES", "PT", "DK", "SE", "NO", "FI", "PL", "CZ", "SK", "HU",
        "RO", "BG", "GR", "HR", "SI", "EE", "LV", "LT", "CY", "MT", "IS"]


def lire():
    from google.cloud import bigquery
    c = bigquery.Client(project=os.environ.get("GCP_PROJET", "monark-517415"))
    q = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "google_requete.sql"), encoding="utf-8").read()
    p = [bigquery.ArrayQueryParameter("themes", "STRING", list(THEMES)), bigquery.ArrayQueryParameter("pays", "STRING", PAYS)]
    j = c.query(q, job_config=bigquery.QueryJobConfig(query_parameters=p))
    rows = [dict(r.items()) for r in j.result()]
    print(f"{len(rows)} annonceurs, {round((j.total_bytes_billed or 0) / 1e9, 1)} Go lus", flush=True)
    return json.loads(json.dumps(rows, default=str))


def preparer(rows):
    out = []
    for r in rows:
        actives = r.get("actives") or 0
        # Boutique e-commerce : surtout des annonces image (Shopping, PMax) ; une appli ou un jeu fait surtout de la vidéo YouTube.
        if actives == 0 or (r.get("image") or 0) / actives < 0.3 or PAS_BOUTIQUE.search(r.get("nom") or ""): continue
        regs = [x for x in (r.get("top_regions") or []) if x in PAYS]
        if not regs: continue
        out.append({
            "domaine": f"{r['advertiser_id'].lower()}.annonceur",   # pas de site connu dans ces données : identifiant Google
            "niche": THEMES.get(r.get("theme"), ""), "pays": regs[0], "actives": r.get("actives") or 0,
            "nom": r.get("nom") or "", "annonceur": r.get("nom") or "", "siege": r.get("pays") or "", "theme": r.get("theme"),
            "premiereAnnonce": r.get("premier"), "total": r.get("total"),
            "formats": {"texte": r.get("texte") or 0, "image": r.get("image") or 0, "video": r.get("video") or 0},
            "plusVieille": r.get("plus_vieille"), "nouvelles7j": r.get("nouvelles7j"), "nouvelles30j": r.get("nouvelles30j"),
            "vues": r.get("vues_ue") or 0, "regions": regs,
            "annonces": [{"lien": m["url"], "genre": {"TEXT": "texte", "IMAGE": "image", "VIDEO": "video"}.get(m["fmt"] or "", ""), "jours": m["jours"], "debut": m.get("debut")} for m in (r.get("meilleures") or [])],
            "lienGoogle": f"https://adstransparency.google.com/advertiser/{r['advertiser_id']}?region=anywhere", "source": "officielle",
        })
    return out


def envoyer(liste):
    url, cle = os.environ["SERVEUR_URL"].rstrip("/"), os.environ["SERVEUR_CLE"]
    for i in range(0, len(liste), 300):
        req = urllib.request.Request(url + "/api/admin/google/boutiques", data=json.dumps({"boutiques": liste[i:i + 300]}).encode(),
                                     headers={"x-admin-cle": cle, "content-type": "application/json", "user-agent": "notebook-runner"}, method="POST")
        with urllib.request.urlopen(req, timeout=120) as r: print("envoi", r.status, r.read()[:100], flush=True)


if __name__ == "__main__":
    rows = json.load(open(sys.argv[1], encoding="utf-8")) if len(sys.argv) > 1 else lire()
    liste = preparer(rows)
    json.dump(liste, open("google.json", "w", encoding="utf-8"), ensure_ascii=False)
    if os.environ.get("ENVOYER"): envoyer(liste)
