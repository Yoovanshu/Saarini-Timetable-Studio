// Screenshot every style tile at 1366px wide (full page) into design/screenshots/.
// Run from the repo root:  node design/screenshot_tiles.mjs
// Uses the Playwright install in frontend/node_modules.
import { readdirSync, mkdirSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
const here = path.dirname(fileURLToPath(import.meta.url))
const { chromium } = await import(pathToFileURL(path.join(here, '../frontend/node_modules/playwright-core/index.mjs')).href)
const tiles = path.join(here, 'tiles')
const out = path.join(here, 'screenshots')
mkdirSync(out, { recursive: true })
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: 1 })
for (const f of readdirSync(tiles).filter((x) => x.endsWith('.html'))) {
  await page.goto(pathToFileURL(path.join(tiles, f)).href)
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: path.join(out, f.replace('.html', '.png')), fullPage: true })
  console.log('screenshot', f)
}
await browser.close()
