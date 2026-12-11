import asyncio, sys, moteur
async def m():
    await moteur.demarrer()
    nav = await moteur.navigateur()
    ctx = await nav.new_context(locale="fr-FR", user_agent=moteur.UA, viewport={"width": 1400, "height": 1600})
    page = await ctx.new_page()
    await page.goto(f"https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country=FR&id={sys.argv[1]}", wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(6000)
    t = await page.evaluate("() => [...document.querySelectorAll('[role=dialog]')].map(d => d.innerText.slice(0,300)).join('\\n=====\\n') + '\\n#####\\n' + document.body.innerText.slice(0,600)")
    print(t)
    print('VAL', await moteur.couverture(sys.argv[1], 'FR', True))
asyncio.run(m())
