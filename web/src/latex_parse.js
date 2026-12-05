/* LaTeX 源码解析：把源码框里的公式还原成公式树。
 * 对应 formula_editor_app/latex_parse.py，两边规则必须保持一致：
 * 与 serializeItem 互逆，只覆盖编辑器自身导出的封闭子集；超出范围抛 ParseSourceError，
 * 由调用方保留画布不动——绝不把不认识的内容塞进文本，否则二次导出会丢内容。
 */
'use strict';

class ParseSourceError extends Error {
  constructor(message, position) {
    super(message);
    this.name = 'ParseSourceError';
    this.position = Math.max(0, position || 0);
  }

  toString() {
    return this.message + '（第 ' + (this.position + 1) + ' 个字符附近）';
  }
}

// -- 反向表 -------------------------------------------------------------------
// SYMBOL_LATEX 的值都是命令字符串（少数带尾随空格，避免和后面的字母粘连）：
// 这里反转成「命令 -> 字形」，并记住是否需要吃掉一个尾随空格。
const COMMAND_GLYPHS = (() => {
  const map = Object.create(null);
  for (const glyph of Object.keys(SYMBOL_LATEX)) {
    const latex = SYMBOL_LATEX[glyph];
    const text = latex.trim();
    if (!text.startsWith('\\')) continue; // ^{\prime} 这类交给角标解析的撇号特判
    map[text] = { glyph, eatsSpace: latex !== latex.replace(/\s+$/, '') };
  }
  return map;
})();

const ACCENT_MARKS = (() => {
  const map = Object.create(null);
  for (const mark of Object.keys(ACCENT_LATEX)) map[ACCENT_LATEX[mark]] = mark;
  return map;
})();

// 结构类命令：解析器直接展开成公式树，不当作字符。
const STRUCTURE_COMMANDS = [
  '\\frac',
  '\\sqrt',
  '\\sum',
  '\\int',
  '\\mathrm',
  '\\begin',
  '\\end',
  '\\,', // 积分里的细空格分隔符
  '\\\\', // 矩阵换行
  '\\{',
  '\\}',
  '\\prime', // 画布上的 ′ / ″，导出成 ^{\prime}
  '\\left',
  '\\right',
];

// 需要按「最长匹配」找命令：\not\subset 不能被 \not 截断，\infty 也不能被 \in 截断。
const KNOWN_COMMANDS = Array.from(
  new Set([
    ...Object.keys(COMMAND_GLYPHS),
    ...Object.keys(ACCENT_MARKS),
    ...STRUCTURE_COMMANDS,
  ]),
).sort((a, b) => Array.from(b).length - Array.from(a).length);

// 撇号：画布上的 ′ / ″ 导出为 ^{\prime} / ^{\prime\prime}，解析时要能还原回文本。
const PRIME_CHARS = ['′', '″'];
const MATRIX_NAMES = ['pmatrix', 'bmatrix', 'vmatrix', 'matrix'];

function primeTextOf(count) {
  if (count <= 0) return '';
  if (count === 1) return '′';
  if (count === 2) return '″';
  return '′'.repeat(count);
}

/** 全是撇号时返回个数，否则返回 null。 */
function primeCountOf(items) {
  let total = 0;
  for (const item of items) {
    if (item.kind !== 'text' || !item.editable) return null;
    if (!item.text) return null;
    for (const char of item.text) {
      if (char === '′') total += 1;
      else if (char === '″') total += 2;
      else return null;
    }
  }
  return total || null;
}

// -- 槽位装配 ----------------------------------------------------------------

/** 合并相邻、正体属性一致的可编辑文本，还原出画布上的一个文本块。 */
function mergeSourceText(items) {
  const merged = [];
  for (const item of items) {
    const last = merged[merged.length - 1];
    if (
      item.kind === 'text'
      && last
      && last.kind === 'text'
      && last.editable === item.editable
      && last.upright === item.upright
      && !last.free
    ) {
      last.text += item.text;
      continue;
    }
    merged.push(item);
  }
  return merged;
}

/** 结构内部的格位：为空时补一个必填方框，与 model.newSlot 一致。 */
function sourceSlot(items, role, row) {
  const merged = mergeSourceText(items);
  return {
    items: merged.length ? merged : [{ kind: 'placeholder', free: false }],
    role: role,
    row: !!row,
  };
}

/** 去掉文本块首尾的空格：序列化在矩阵的 & / \\ 两侧会插入空格。 */
function trimSourceEdges(items) {
  if (items.length && items[0].kind === 'text' && items[0].editable) {
    items[0].text = items[0].text.replace(/^\s+/, '');
    if (!items[0].text) items.shift();
  }
  if (items.length && items[items.length - 1].kind === 'text' && items[items.length - 1].editable) {
    const last = items[items.length - 1];
    last.text = last.text.replace(/\s+$/, '');
    if (!last.text) items.pop();
  }
  return items;
}

/** \mathrm{} 里的内容一律按正体文本绘制。 */
function setSourceUpright(items) {
  const walk = (entries) => {
    for (const entry of entries) {
      if (entry.kind === 'text' && entry.editable) entry.upright = true;
      for (const child of childSlots(entry)) walk(child.items);
    }
  };
  walk(items);
}

/** 把首项的 d 拆出去，返回剩余内容（微分结构用）；首项不是 d 时返回 null。 */
function splitLeadingD(items) {
  if (!items.length) return null;
  const first = items[0];
  if (first.kind !== 'text') return null;
  if (!first.editable || !first.text.startsWith('d')) return null;
  const rest = Array.from(first.text).slice(1).join('');
  const remainder = [];
  // 规范形式里变量是普通（斜体）文本，这里跟着还原，保证二次导出稳定。
  if (rest) remainder.push(textRun(rest));
  remainder.push(...items.slice(1));
  return remainder;
}

// -- 解析器 -------------------------------------------------------------------

class SourceParser {
  constructor(text) {
    this.chars = Array.from(text);
    this.pos = 0;
    this.length = this.chars.length;
    this.stopExtra = '';
    this.stopAtDifferential = false;
  }

  // -- 基础 ---------------------------------------------------------------
  fail(message) {
    throw new ParseSourceError(message, this.pos);
  }

  eof() {
    return this.pos >= this.length;
  }

  peek(offset) {
    const index = this.pos + (offset || 0);
    return index < this.length ? this.chars[index] : '';
  }

  startsWith(token) {
    const target = Array.from(token);
    if (this.pos + target.length > this.length) return false;
    for (let i = 0; i < target.length; i += 1) {
      if (this.chars[this.pos + i] !== target[i]) return false;
    }
    return true;
  }

  slice(start, end) {
    return this.chars.slice(start, end).join('');
  }

  advance(count) {
    this.pos += count === undefined ? 1 : count;
  }

  /** 吃掉序列化在结构参数之间插入的那一个空格（固定一个，不贪多）。 */
  consumeSpace() {
    if (this.peek() === ' ') this.pos += 1;
  }

  atBoundary() {
    const char = this.peek();
    if (!char) return true;
    if (char === '}' || char === '&') return true;
    if (this.stopExtra.includes(char)) return true;
    if (char === '\\' && (this.startsWith('\\\\') || this.startsWith('\\end{'))) return true;
    if (this.stopAtDifferential && (this.startsWith('\\,') || this.startsWith('\\mathrm{d'))) {
      return true;
    }
    return false;
  }

  // -- 序列 ---------------------------------------------------------------
  parseItems(extraStop) {
    const savedExtra = this.stopExtra;
    this.stopExtra = extraStop || '';
    try {
      const items = [];
      while (!this.eof() && !this.atBoundary()) {
        const char = this.peek();
        if (char === '^' || char === '_') this.parseScript(items);
        else if (char === '{') this.attachGroup(items);
        else this.parseAtom(items);
      }
      return items;
    } finally {
      this.stopExtra = savedExtra;
    }
  }

  /** 解析 { … }：返回大括号里的内容（不装配成槽位）。 */
  parseGroupItems() {
    if (this.peek() !== '{') this.fail('缺少左花括号 {');
    this.advance();
    const items = this.parseItems('');
    if (this.peek() !== '}') this.fail('缺少右花括号 }');
    this.advance();
    return items;
  }

  parseRequiredGroup(role) {
    this.consumeSpace();
    if (this.peek() !== '{') this.fail(role + '需要用花括号括起来');
    return this.parseGroupItems();
  }

  /** {…} 既是分组也可以当角标底数：紧跟 ^ / _ 时整组当底数。 */
  attachGroup(items) {
    const group = this.parseGroupItems();
    if (this.peek() === '^' || this.peek() === '_') {
      this.appendScript(items, group);
      return;
    }
    items.push(...group);
  }

  // -- 文本与命令 ---------------------------------------------------------
  appendText(items, text, upright) {
    if (!text) return;
    const last = items[items.length - 1];
    if (
      last
      && last.kind === 'text'
      && last.editable
      && last.upright === !!upright
      && !last.free
    ) {
      last.text += text;
      return;
    }
    items.push(textRun(text, upright ? { upright: true } : undefined));
  }

  /** 撇号并回前面的文本块；没有可并的就单独成块。 */
  appendPrimeText(items, count) {
    const text = primeTextOf(count);
    const last = items[items.length - 1];
    if (last && last.kind === 'text' && last.editable) {
      last.text += text;
      return;
    }
    items.push(textRun(text));
  }

  parseAtom(items) {
    const char = this.peek();
    if (char === '\\') {
      this.parseCommand(items);
      return;
    }
    if (char === PLACEHOLDER) {
      this.advance();
      items.push({ kind: 'placeholder', free: false });
      return;
    }
    const start = this.pos;
    while (!this.eof()) {
      const current = this.peek();
      if (current === '\\' || '{}&^_'.includes(current)) break;
      if (current === PLACEHOLDER || this.stopExtra.includes(current)) break;
      this.advance();
    }
    if (this.pos === start) this.fail('无法识别的内容「' + char + '」');
    this.appendText(items, this.slice(start, this.pos));
  }

  matchCommand() {
    for (const name of KNOWN_COMMANDS) {
      if (this.startsWith(name)) return name;
    }
    return null;
  }

  parseCommand(items) {
    const name = this.matchCommand();
    if (name === null) {
      const start = this.pos;
      let index = this.pos + 1;
      while (index < this.length && /[A-Za-z]/.test(this.chars[index])) index += 1;
      const unknown = this.slice(start, Math.max(index, start + 2));
      this.fail('暂不支持的命令 ' + unknown);
    }
    this.advance(Array.from(name).length);

    if (name === '\\frac') {
      items.push(this.parseFraction());
      return;
    }
    if (name === '\\sum') {
      items.push(this.parseSum());
      return;
    }
    if (name === '\\int') {
      items.push(this.parseIntegral());
      return;
    }
    if (name === '\\sqrt') {
      items.push(this.parseRoot());
      return;
    }
    if (name === '\\mathrm') {
      const group = this.parseRequiredGroup('正体文本');
      setSourceUpright(group);
      items.push(...group);
      return;
    }
    if (name === '\\begin') {
      items.push(this.parseEnvironment());
      return;
    }
    if (name === '\\end') this.fail('多余的 \\end');
    if (Object.prototype.hasOwnProperty.call(ACCENT_MARKS, name)) {
      const mark = ACCENT_MARKS[name];
      const body = this.parseRequiredGroup('顶标内容');
      items.push({ kind: 'accent', body: sourceSlot(body, '顶标内容', false), mark: mark });
      return;
    }
    if (name === '\\,') {
      // 细空格：只作分隔符，不产生内容。
      this.consumeSpace();
      return;
    }
    if (name === '\\prime') {
      this.appendPrimeText(items, 1);
      return;
    }
    if (name === '\\{' || name === '\\}') {
      this.appendText(items, name.charAt(1));
      return;
    }
    if (name === '\\left' || name === '\\right') {
      this.fail('暂不支持 \\left / \\right 定界符');
    }

    const entry = COMMAND_GLYPHS[name];
    if (!entry) this.fail('暂不支持的命令 ' + name);
    this.appendText(items, entry.glyph);
    if (entry.eatsSpace) this.consumeSpace();
  }

  // -- 角标 ---------------------------------------------------------------
  parseScriptArgument() {
    if (this.eof()) this.fail('角标缺少内容');
    if (this.peek() === '{') return this.parseGroupItems();
    if (this.atBoundary()) this.fail('角标缺少内容');
    return this.parseSingleAtom();
  }

  /** 没有大括号时，LaTeX 的角标只取一个字符（或一条命令）。 */
  parseSingleAtom() {
    const items = [];
    const char = this.peek();
    if (char === '\\') {
      this.parseCommand(items);
      return items;
    }
    if (char === PLACEHOLDER) {
      this.advance();
      items.push({ kind: 'placeholder', free: false });
      return items;
    }
    if ('{}&^_]'.includes(char)) this.fail('角标缺少内容');
    this.advance();
    this.appendText(items, char);
    return items;
  }

  /** 没有大括号的角标：x^2 / a_1，底数取前一个元素。 */
  parseScript(items) {
    const mark = this.peek();
    this.advance();
    const argument = this.parseScriptArgument();
    const count = mark === '^' ? primeCountOf(argument) : null;
    if (count) {
      this.appendPrimeText(items, count);
      return;
    }
    if (!items.length) this.fail('角标前面缺少底数');
    const baseItems = this.takeBase(items);
    items.push(this.makeScript(baseItems, mark, argument));
  }

  /** {…}^ / {…}_：大括号里整组作为底数。 */
  appendScript(items, baseItems) {
    const mark = this.peek();
    this.advance();
    const argument = this.parseScriptArgument();
    const count = mark === '^' ? primeCountOf(argument) : null;
    if (count) {
      items.push(...baseItems);
      this.appendPrimeText(items, count);
      return;
    }
    items.push(this.makeScript(baseItems, mark, argument));
  }

  /** 取前一个元素做底数；多字符文本只拆最后一个字符（与 LaTeX 一致）。 */
  takeBase(items) {
    const last = items.pop();
    if (last.kind === 'text' && last.editable) {
      const chars = Array.from(last.text);
      if (chars.length > 1) {
        const char = chars[chars.length - 1];
        last.text = chars.slice(0, -1).join('');
        items.push(last);
        return [textRun(char)];
      }
    }
    return [last];
  }

  makeScript(baseItems, mark, argument) {
    if (baseItems.length === 1) {
      const node = baseItems[0];
      if (node.kind === 'subscript' && mark === '^') {
        return {
          kind: 'sub_sup',
          base: node.base,
          subscript: node.subscript,
          superscript: sourceSlot(argument, '上标', false),
        };
      }
      if (node.kind === 'power' && mark === '_') {
        return {
          kind: 'sub_sup',
          base: node.base,
          subscript: sourceSlot(argument, '下标', false),
          superscript: node.exponent,
        };
      }
    }
    const base = sourceSlot(baseItems, mark === '^' ? '上标底数' : '下标底数', false);
    if (mark === '^') {
      return { kind: 'power', base: base, exponent: sourceSlot(argument, '上标', false) };
    }
    return { kind: 'subscript', base: base, subscript: sourceSlot(argument, '下标', false) };
  }

  // -- 结构 ---------------------------------------------------------------
  parseFraction() {
    const numeratorItems = this.parseRequiredGroup('分式的分子');
    const denominatorItems = this.parseRequiredGroup('分式的分母');
    const derivative = this.asDerivative(numeratorItems, denominatorItems);
    if (derivative !== null) return derivative;
    return {
      kind: 'fraction',
      numerator: sourceSlot(numeratorItems, '分子', false),
      denominator: sourceSlot(denominatorItems, '分母', false),
    };
  }

  /**
   * \frac{\mathrm{d}x}{\mathrm{d}y} 还原成「微分」结构。
   * 分子分母都要以 d 开头、且 d 后面都还有内容才认定是微分；
   * \frac{d}{d} 这类没有变量的写法按普通分式处理，避免凭空多出方框。
   */
  asDerivative(numeratorItems, denominatorItems) {
    const numeratorRest = splitLeadingD(numeratorItems);
    const denominatorRest = splitLeadingD(denominatorItems);
    if (numeratorRest === null || denominatorRest === null) return null;
    return {
      kind: 'fraction',
      numerator: {
        items: [textRun('d', { upright: true, editable: false }), ...mergeSourceText(numeratorRest)],
        role: '微分分子',
        row: true,
      },
      denominator: {
        items: [textRun('d', { upright: true, editable: false }), ...mergeSourceText(denominatorRest)],
        role: '微分分母',
        row: true,
      },
    };
  }

  /** _{…} / ^{…} 形式的参数；容忍 \sum_i^n 这种不加大括号的写法。 */
  parseScriptGroup(mark) {
    this.consumeSpace();
    if (this.peek() !== mark) return [];
    this.advance();
    this.consumeSpace();
    if (this.peek() === '{') return this.parseGroupItems();
    if (this.atBoundary()) return [];
    return this.parseScriptArgument();
  }

  parseSum() {
    const lower = this.parseScriptGroup('_');
    const upper = this.parseScriptGroup('^');
    this.consumeSpace();
    const body = this.parseItems('');
    return {
      kind: 'sum',
      lower: sourceSlot(lower, '求和下限', false),
      upper: sourceSlot(upper, '求和上限', false),
      body: sourceSlot(body, '求和项', true),
    };
  }

  parseIntegral() {
    const lower = this.parseScriptGroup('_');
    const upper = this.parseScriptGroup('^');
    this.consumeSpace();

    const saved = this.stopAtDifferential;
    this.stopAtDifferential = true;
    let body = [];
    try {
      body = this.parseItems('');
    } finally {
      this.stopAtDifferential = saved;
    }
    const varItems = this.consumeDifferential();

    return {
      kind: 'integral',
      lower: sourceSlot(lower, '积分下限', false),
      upper: sourceSlot(upper, '积分上限', false),
      body: sourceSlot(body, '被积函数', true),
      var: sourceSlot(varItems, '积分变量', false),
    };
  }

  /** 吃掉 \,\mathrm{d} 并返回积分变量部分的内容。 */
  consumeDifferential() {
    if (this.startsWith('\\,')) this.advance(2);
    if (!this.startsWith('\\mathrm{d')) return [];
    this.advance(Array.from('\\mathrm').length);
    const items = this.parseGroupItems();
    const rest = splitLeadingD(items);
    if (rest === null) return [];
    return mergeSourceText(rest).concat(this.parseItems(''));
  }

  parseRoot() {
    let indexItems = null;
    this.consumeSpace();
    if (this.peek() === '[') {
      this.advance();
      indexItems = this.parseItems(']');
      if (this.peek() !== ']') this.fail('n 次根缺少右中括号 ]');
      this.advance();
    }
    this.consumeSpace();
    let radicand;
    if (this.peek() === '{') {
      radicand = this.parseGroupItems();
    } else if (this.atBoundary()) {
      this.fail('被开方数不能为空');
    } else {
      // 容忍 \sqrt x / \sqrt[3]x。
      radicand = this.parseScriptArgument();
    }
    return {
      kind: 'root',
      radicand: sourceSlot(radicand, '被开方数', false),
      index: indexItems === null ? null : sourceSlot(indexItems, '根指数', false),
    };
  }

  parseEnvironment() {
    const name = this.readEnvironmentName();
    if (!MATRIX_NAMES.includes(name)) this.fail('暂不支持环境 ' + name);
    const rows = [];
    let row = [];
    for (;;) {
      const cell = this.parseItems('');
      row.push(sourceSlot(trimSourceEdges(cell), '矩阵元素', false));
      if (this.peek() === '&') {
        this.advance();
        this.consumeSpace();
        continue;
      }
      if (this.startsWith('\\\\')) {
        this.advance(2);
        this.consumeSpace();
        rows.push(row);
        row = [];
        continue;
      }
      break;
    }
    rows.push(row);
    if (!this.startsWith('\\end{')) this.fail('矩阵缺少 \\end');
    this.advance(Array.from('\\end').length);
    const endName = this.readEnvironmentName();
    if (endName !== name) this.fail('\\begin{' + name + '} 与 \\end{' + endName + '} 不匹配');
    return { kind: 'matrix', rows: rows };
  }

  /** 读取 {pmatrix} 形式的环境名（\begin / \end 已消费）。 */
  readEnvironmentName() {
    this.consumeSpace();
    if (this.peek() !== '{') this.fail('环境名需要用花括号括起来');
    this.advance();
    const start = this.pos;
    while (!this.eof() && this.peek() !== '}') this.advance();
    const name = this.slice(start, this.pos);
    if (this.peek() !== '}') this.fail('环境名缺少右花括号 }');
    this.advance();
    return name;
  }
}

/** 去掉 $$ 包裹并把换行压成空格：画布上的公式是单行的。 */
function flattenFormulaSource(source) {
  const text = stripMathDelimiters(String(source).replace(/\r\n/g, '\n').replace(/\r/g, '\n'));
  return text.replace(/\n/g, ' ').replace(/\t/g, ' ').trim();
}

/** 把源码框里的文本解析成公式树；失败时抛 ParseSourceError。 */
function parseFormulaSource(source) {
  const text = flattenFormulaSource(source);
  if (!text) return { items: [{ kind: 'placeholder', free: true }], role: '公式', row: true };
  if (text.includes('$')) {
    throw new ParseSourceError('源码里出现了 $，这里只能编辑单条公式', text.indexOf('$'));
  }

  const parser = new SourceParser(text);
  const items = parser.parseItems('');
  if (!parser.eof()) parser.fail('无法识别的内容「' + parser.peek() + '」');
  if (!items.length) return { items: [{ kind: 'placeholder', free: true }], role: '公式', row: true };
  return { items: mergeSourceText(items), role: '公式', row: true };
}

/** 自检用：serialize(parse(source)) === source。 */
function roundtripOk(source) {
  try {
    return serializeSlot(parseFormulaSource(source)) === source;
  } catch (err) {
    if (err instanceof ParseSourceError) return false;
    throw err;
  }
}
