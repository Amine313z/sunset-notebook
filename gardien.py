"""Gardien (13/12/2026) : GitHub saute souvent les passages programmés.
Toutes les 10 min, il regarde si chaque robot a bien tourné depuis son dernier horaire prévu, sinon il le relance.
Il garde aussi la chaîne des robots résidents : avant la fin, il met le suivant en file.
Journal public : seulement les noms des robots, rien sur les produits ni le serveur."""
import asyncio, datetime as dt, os, sys, time
import httpx

API = "https://api.github.com/repos/" + os.environ.get("GH_REPO", "Amine313z/sunset-notebook")
H = {"Authorization": "Bearer " + os.environ.get("GH_TOKEN", ""), "Accept": "application/vnd.github+json"}
# Horaires UTC (heure, minute), les mêmes que les « cron » des fichiers .yml.
PLAN = {
    # 15/12/2026 : 8 passages par jour (mêmes horaires que les .yml) ; GitHub avait sauté Europe et le 2e relais.
    "bestus.yml": [(h, 0) for h in range(0, 24, 3)],
    "europe.yml": [(h, 30) for h in range(1, 23, 3)],
    "tri.yml": [(7, 0)],
    "annuaire.yml": [(5, 30), (9, 30), (13, 30), (17, 30), (21, 30)],
}
GRACE = 20 * 60          # on laisse 20 min à GitHub pour lancer lui-même
TROP_VIEUX = 6 * 3600    # un passage manqué depuis plus de 6 h n'est plus relancé (le suivant arrive)
SERVEUR = os.environ.get("SERVEUR_URL", "").rstrip("/")


def dernier_horaire(wf, now):
    meilleurs = []
    for j in (0, 1):
        jour = (now - dt.timedelta(days=j)).date()
        for h, m in PLAN[wf]:
            t = dt.datetime(jour.year, jour.month, jour.day, h, m, tzinfo=dt.timezone.utc)
            if t <= now - dt.timedelta(seconds=GRACE): meilleurs.append(t)
    return max(meilleurs)


async def runs(c, wf, n=5):
    r = await c.get(f"{API}/actions/workflows/{wf}/runs", params={"per_page": n}, headers=H)
    r.raise_for_status()
    return r.json().get("workflow_runs", [])


async def serveur_ouvert(c):
    # Cloudflare répond 429 quand la limite du jour est atteinte : inutile de lancer un robot qui enverra ses résultats.
    if not SERVEUR: return True
    try: return (await c.get(SERVEUR + "/", timeout=15)).status_code not in (429, 500, 502, 503, 504)
    except Exception: return False


async def lancer(c, wf, essai):
    if essai: print("gardien (essai) : lancerait", wf, flush=True); return
    r = await c.post(f"{API}/actions/workflows/{wf}/dispatches", json={"ref": "main"}, headers=H)
    print("gardien : relance", wf, r.status_code, flush=True)


async def verifier(c, essai=False):
    now = dt.datetime.now(dt.timezone.utc)
    ouvert = None
    for wf in PLAN:
        t = dernier_horaire(wf, now)
        if (now - t).total_seconds() > TROP_VIEUX: continue
        deja = [r for r in await runs(c, wf) if dt.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) >= t - dt.timedelta(minutes=5)]
        if deja: continue
        if ouvert is None: ouvert = await serveur_ouvert(c)
        if not ouvert: print("gardien : serveur fermé, relance de", wf, "repoussée", flush=True); continue
        await lancer(c, wf, essai)
    # 2e relais de lecteurs (run2) : toujours un en marche ou en file.
    actifs = [r for r in await runs(c, "run2.yml", 5) if r["status"] in ("queued", "pending", "waiting", "requested", "in_progress")]
    if not actifs: await lancer(c, "run2.yml", essai)


async def chaine(c, essai=False):
    # Met en file le prochain passage des robots résidents s'il n'y en a pas déjà un.
    moi = os.environ.get("GITHUB_RUN_ID", "")
    autres = [r for r in await runs(c, "run.yml", 10) if str(r["id"]) != moi and r["status"] in ("queued", "pending", "waiting", "requested", "in_progress")]
    if not autres: await lancer(c, "run.yml", essai)


async def boucle(fin):
    async with httpx.AsyncClient(timeout=20) as c:
        chaine_faite = False
        while time.time() < fin:
            try:
                await verifier(c)
                if not chaine_faite and fin - time.time() < 20 * 60:
                    await chaine(c); chaine_faite = True
            except Exception as e:
                print("gardien :", type(e).__name__, flush=True)
            await asyncio.sleep(600)


if __name__ == "__main__":
    async def essai():
        async with httpx.AsyncClient(timeout=20) as c:
            await verifier(c, essai=True); await chaine(c, essai=True)
    asyncio.run(essai()) if "--essai" in sys.argv else None
