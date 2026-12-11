import asyncio, re, json
from playwright.async_api import async_playwright
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
async def m():
    async with async_playwright() as p:
        nav = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = await nav.new_context(locale="fr-FR", user_agent=UA, viewport={"width": 1400, "height": 1600})
        page = await ctx.new_page()
        for u in ["https://fr.aliexpress.com/w/wholesale-posture-corrector.html", "https://fr.aliexpress.com/item/1005006143454536.html"]:
            try:
                await page.goto(u, wait_until="domcontentloaded", timeout=45000); await page.wait_for_timeout(6000)
                h = await page.content(); t = await page.evaluate("() => document.body.innerText.slice(0, 400)")
                print("URL", page.url[:100], "| titre", (await page.title())[:80])
                print("  items:", len(set(re.findall(r"/item/(\d{10,})", h))), "| captcha:", bool(re.search(r"captcha|punish|slide to verify|baxia", h, re.I)), "| prix:", re.findall(r"€\s?\d+[,.]\d{2}|\d+[,.]\d{2}\s?€", t)[:3])
                print("  texte:", t.replace("\n", " ")[:250])
            except Exception as e: print("ERREUR", u, e)
        await nav.close()
asyncio.run(m())
