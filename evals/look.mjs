// 한글 문서를 쪽 그림(PNG)으로 뽑는다. 모양을 눈으로 보고 견주는 데 쓴다.
//   RHWP_RUNTIME=엔진폴더 SHARP=sharp가_든_node_modules node look.mjs 문서.hwpx 폴더 [쪽 수]
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
const R = process.env.RHWP_RUNTIME
const sharp = createRequire(path.join(process.env.SHARP, 'x.js'))('sharp')
globalThis.measureTextWidth = (font, text) => {
  const size = Number(String(font).match(/([\d.]+)px/)?.[1] || 13.33)
  return Math.max(1, [...String(text)].reduce((w, ch) => w + (/\s/.test(ch) ? 0.3 : /[　-￿]/.test(ch) ? 1 : 0.55) * size, 0))
}
const m = await import(R + '/rhwp.js')
m.initSync({ module: fs.readFileSync(R + '/rhwp_bg.wasm') })
const [, , file, out, max] = process.argv
const d = new m.HwpDocument(new Uint8Array(fs.readFileSync(file)))
const n = d.pageCount()
fs.mkdirSync(out, { recursive: true })
for (let i = 0; i < Math.min(n, Number(max || 4)); i++)
  await sharp(Buffer.from(d.renderPageSvg(i)), { density: 96 }).flatten({ background: '#fff' }).resize({ width: 900 }).png().toFile(path.join(out, `p${i + 1}.png`))
console.log(n)
