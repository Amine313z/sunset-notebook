"""Fournisseurs en plus d'AliExpress (13/12/2026) : DHgate (grossistes à l'unité) et Made-in-China (usines).
Choisis après essai depuis le robot : pages de recherche publiques qui répondent normalement, sans CAPTCHA ni connexion.
Alibaba (CAPTCHA), 1688 (connexion obligatoire) et Banggood (refus) ne sont pas utilisés : on ne contourne aucune protection."""
import re, urllib.parse
import moteur

SITES = {
    "dhgate": ("https://www.dhgate.com/wholesale/search.do?searchkey={q}", r"dhgate\.com/product/[^/]+/\d+\.html", "DHgate"),
    "madeinchina": ("https://www.made-in-china.com/products-search/hot-china-products/{u}.html", r"made-in-china\.com/product/[A-Za-z0-9]+/", "Made-in-China"),
}
JS = r"""(motif) => {
  const re = new RegExp(motif), vus = new Set(), out = [];
  const vraie = (u) => !!u && /^(https?:)?\/\//.test(u) && !/micstatic\.com|\.(svg|gif)(\?|$)|\/(icons?|landing|sprites?)\/|\/(space|spacer|blank|loading|placeholder|transparent)[_.]/i.test(u);
  const prixDe = (t) => { const m = t.match(/(US\s?\$|\$|€|EUR|USD)\s?([\d]+(?:[.,]\d+)?)(?:\s?[-–~]\s?(?:US\s?\$|\$)?\s?([\d]+(?:[.,]\d+)?))?/i); return m ? { min: parseFloat(m[2].replace(',', '.')), max: m[3] ? parseFloat(m[3].replace(',', '.')) : null, devise: /€|EUR/i.test(m[1]) ? 'EUR' : 'USD' } : null; };
  for (const a of document.querySelectorAll('a[href]')) {
    const h = a.href.split('?')[0].split('#')[0]; if (!re.test(h) || vus.has(h)) continue;
    let carte = a;
    for (let k = 0, p = a.parentElement; k < 7 && p; k++, p = p.parentElement) {
      const liens = new Set([...p.querySelectorAll('a[href]')].map(x => x.href.split('?')[0].split('#')[0]).filter(x => re.test(x)));
      if (liens.size > 1) break; carte = p;
    }
    // 30/12/2026 : la vraie photo seulement (jamais l'image vide d'attente ni une icône de badge).
    const adresses = (i) => [i.currentSrc, i.src, i.dataset.src, i.dataset.original, i.getAttribute('data-original'), i.dataset.lazySrc].filter(vraie);
    const im = [...carte.querySelectorAll('img')].find((i) => adresses(i).length) || null; const txt = (carte.innerText || '').replace(/\s+\n/g, '\n');
    const lignes = txt.split('\n').map(s => s.trim()).filter(Boolean);
    const titre = (a.title || (im && im.alt) || lignes.sort((x, y) => y.length - x.length)[0] || '').trim();
    const src = im ? adresses(im)[0] : '';
    const moq = (txt.match(/(\d[\d,]*)\s*(pieces?|pcs|piece|sets?|units?)\s*\(?\s*(moq|min\.? ?order)/i) || txt.match(/min\.? ?order[^\d]{0,12}(\d[\d,]*)/i) || [])[1];
    vus.add(h); out.push({ id: h, lien: h, titre: titre.slice(0, 160), image: src.startsWith('//') ? 'https:' + src : src, prix: prixDe(txt), minCommande: moq ? parseInt(moq.replace(/,/g, '')) : null });
  }
  return out.filter(x => x.image && x.image.startsWith('http'));
}"""

async def recherche(nom, q):
    url, motif, joli = SITES[nom]
    nav = await moteur.navigateur()
    ctx = await nav.new_context(locale="en-US", user_agent=moteur.UA, viewport={"width": 1400, "height": 1600})
    try:
        page = await ctx.new_page()
        await page.route(re.compile(r".*\.(png|gif|mp4|woff2?)(\?.*)?$"), lambda r: r.abort())
        await page.goto(url.format(q=urllib.parse.quote_plus(q), u=urllib.parse.quote(q.replace(" ", "_"))), wait_until="domcontentloaded", timeout=30000)
        if re.search(r"captcha|verify|login", (await page.title() + page.url).lower()): return None
        l = []
        for _ in range(12):
            await page.wait_for_timeout(400)
            l = await page.evaluate(JS, motif)
            if len(l) >= 20: break
        out = []
        for x in l[:60]:
            p = x.pop("prix") or {}
            out.append({**x, "prix": p.get("min"), "prixMax": p.get("max"), "devise": p.get("devise") or "USD", "source": nom, "nomSource": joli, "photos": [x["image"]]})
        return out
    except Exception as e:
        print(joli, ":", type(e).__name__, flush=True)
        return None
    finally:
        await ctx.close()
