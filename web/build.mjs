/* 构建脚本：把 web/src/*.js 和内置的 KaTeX 内联进 index.template.html，
 * 生成可双击打开、离线也能渲染预览的单文件网页版。
 *
 * 用法：
 *   node web/build.mjs             内联 KaTeX（默认，产物离线可用）
 *   node web/build.mjs --no-katex  瘦身产物，不内联 KaTeX（预览走 CDN，离线回退源码）
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.join(here, 'src');
const order = ['config.js', 'model.js', 'latex_parse.js', 'layout.js', 'controller.js', 'ui.js'];

const args = process.argv.slice(2);
if (args.includes('--help') || args.includes('-h')) {
  console.log('用法：node web/build.mjs [--no-katex]');
  process.exit(0);
}
const inlineKatex = !args.includes('--no-katex');

const parts = order.map((name) => {
  const file = path.join(srcDir, name);
  return '// ===== ' + name + ' =====\n' + fs.readFileSync(file, 'utf8');
});
const script = parts.join('\n\n');

const katexDir = path.join(here, 'vendor', 'katex');
const fontDir = path.join(katexDir, 'fonts');

/** 读 vendor/katex/katex.min.css，把 woff2 字体换成 data URI（丢弃 woff / ttf 备用项）。 */
function buildKatexCss() {
  const cssPath = path.join(katexDir, 'katex.min.css');
  if (!fs.existsSync(cssPath)) {
    console.error('缺少 ' + cssPath + '\n' +
      '请把 KaTeX 的 dist/katex.min.css、dist/katex.min.js 和 dist/fonts/*.woff2 放到 web/vendor/katex/ 下。');
    process.exit(1);
  }
  const css = fs.readFileSync(cssPath, 'utf8');
  const cache = new Map();
  const dataUri = (name) => {
    if (cache.has(name)) return cache.get(name);
    const file = path.join(fontDir, name);
    if (!fs.existsSync(file)) {
      console.error('缺少字体 ' + file);
      process.exit(1);
    }
    const buf = fs.readFileSync(file);
    if (buf.slice(0, 4).toString('latin1') !== 'wOF2') {
      console.error('不是有效的 woff2：' + file);
      process.exit(1);
    }
    const uri = 'url(data:font/woff2;base64,' + buf.toString('base64') + ') format("woff2")';
    cache.set(name, uri);
    return uri;
  };
  // src:url(fonts/X.woff2) format("woff2"),url(fonts/X.woff) format("woff"),url(fonts/X.ttf) format("truetype")
  const fontSrc = /url\(fonts\/([^)]+?)\.woff2\)\s*format\("woff2"\)(?:,\s*url\(fonts\/[^)]+?\)\s*format\("[^"]+"\))*/g;
  const inlined = css.replace(fontSrc, (match, name) => dataUri(name + '.woff2'));
  if (/url\(fonts\//.test(inlined)) {
    console.error('kaTeX CSS 里仍有未内联的字体引用，请检查 katex.min.css 格式。');
    process.exit(1);
  }
  return { css: inlined, fontCount: cache.size };
}

/** 读 vendor/katex/katex.min.js；末尾打上内联标记，供 ui.js 判断不必再拉 CDN。 */
function buildKatexJs() {
  const jsPath = path.join(katexDir, 'katex.min.js');
  if (!fs.existsSync(jsPath)) {
    console.error('缺少 ' + jsPath + '\n' +
      '请把 KaTeX 的 dist/katex.min.js 放到 web/vendor/katex/ 下，或改用 node web/build.mjs --no-katex。');
    process.exit(1);
  }
  const js = fs.readFileSync(jsPath, 'utf8');
  // 内联进 <script> 时不能出现闭合标签，否则 HTML 解析会提前截断。
  if (/<\/script/i.test(js)) {
    console.error('katex.min.js 里含 "</script"，无法安全内联。');
    process.exit(1);
  }
  const version = readKatexVersion();
  return js + '\n;window.__KATEX_INLINE__ = ' + JSON.stringify(version) + ';\n';
}

/** 从 katex.min.js 里取版本号，只用于状态栏提示与自检。 */
function readKatexVersion() {
  const js = fs.readFileSync(path.join(katexDir, 'katex.min.js'), 'utf8');
  const found = /version\s*[:=]\s*"([0-9]+\.[0-9]+\.[0-9]+)"/.exec(js);
  return found ? found[1] : 'unknown';
}

let katexCss = '';
let katexJs = '';
let fontCount = 0;
if (inlineKatex) {
  const built = buildKatexCss();
  katexCss = built.css;
  fontCount = built.fontCount;
  katexJs = buildKatexJs();
}

const template = fs.readFileSync(path.join(here, 'index.template.html'), 'utf8');
const markers = {
  '/*__KATEX_CSS__*/': katexCss,
  '/*__KATEX_JS__*/': katexJs,
  '/*__APP_JS__*/': script,
};
let html = template;
for (const [marker, value] of Object.entries(markers)) {
  if (!template.includes(marker)) {
    console.error('模板里找不到 ' + marker);
    process.exit(1);
  }
  html = html.replace(marker, () => value);
}

const output = path.join(here, 'formula_editor.html');
fs.writeFileSync(output, html, 'utf8');
const sizeKb = (Buffer.byteLength(html, 'utf8') / 1024).toFixed(0);
console.log('已生成 ' + output + '（' + html.length + ' 字符 / ' + sizeKb + ' KB）');
if (inlineKatex) {
  console.log('已内联 KaTeX ' + readKatexVersion() + '：' + fontCount + ' 个 woff2 字体转成 data URI，离线可直接渲染预览。');
} else {
  console.log('未内联 KaTeX：预览将尝试从 CDN 加载，离线时回退显示 LaTeX 源码。');
}
