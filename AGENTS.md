# AGENTS.md

## 项目

公式编辑器：Python 3.12 + Tkinter 自绘画布，可以进行 Markdown编码 和 **交互式公式编辑** 转化实时预览。
入口：`formula_editor.py`；主代码在 `formula_editor_app/`（`web/` 是完整网页版，`web_single/` 是早期迁移原型，`mre_repo/` 是复现，勿混淆）。

## 命令

- 启动：运行 `formula_editor.py`
- 冒烟测试：加上 `--smoke-test`
- 网页版构建：`node web/build.mjs`（生成 `web/formula_editor.html`，单文件、双击打开；默认内联 KaTeX，约 800 KB）；`--no-katex` 生成约 170 KB 瘦身版，预览改走 CDN
- 网页版测试：`node web/parity_test.js`（逻辑与 `smoke.py` 等价）、`node web/dom_test.js`（界面装配 + 内联 KaTeX 离线渲染冒烟）

## 硬性约束

1. 纯逻辑层（model.py / config.py / latex_parse.py / preview.py 的公式树部分）不 import Tkinter。
2. layout.py 只产出 Layout 数据，不直接写 canvas.create_*；app.py 只做叶子 Tk 操作（root.after / messagebox / 剪贴板等约 20 处）。

## 实现说明与已知限制

- 画布是自定义公式编辑器，公式结构可编辑。
- 画布中的字体使用 Cambria（正文、希腊字母）和 Segoe UI Symbol（运算符符号、数集字母）。方框内输入的是普通字符，画布不做完整的 LaTeX 排版：例如 `^2` 会保留为 `^2` 字符，最终排版请以右侧实时预览为准。
- 输出预览使用 **matplotlib mathtext**，支持常用数学结构，但不是完整 LaTeX 引擎。`pmatrix` 矩阵环境不被 mathtext 支持，因此矩阵公式使用自绘画布预览；`\begin{aligned}`、宏包、中文文本等其他不支持语法会在右侧显示错误，但源码仍可复制。
- 画布会随公式自动长高，但高度上限受窗口大小限制；超过上限后会自动缩小字号，而不是继续扩大窗口。
- 非结构型空位（结构左右两侧、初始空白根位置）不再绘制方框，只在获得焦点时显示光标；结构内部的上下限、分子分母、矩阵单元格等必填位置仍显示方框。
- 四则运算等单行、仅两侧填数的算符（`+`、`-`、`×`、`·`、`=` 等）一律按**字符**处理：不生成结构、不画方框、不自动拆分文本，删除时也只删字符本身。这是有意的设计，用来保留负号、`e^{-x^2}` 这类写法。
- 上下标不在符号面板里提供字符字形，统一走「更多符号」→「角标」：插入的是可填写的方框，导出为标准的 `^{}` / `_{}`，不会出现 `x^{2}^{+}` 这类非法写法。
- 画布上的顶标只是一个示意标记：帽子与宽帽子、波浪与宽波浪在画布上画的是同一个字形，横线与上划线都是等宽线；`\widehat`、`\widetilde`、`\overline` 这类宽版命令只在导出和右侧预览里生效。
- 回格 / Delete 的「整体删除算符」规则只对**同一行里相邻的结构**生效：光标在结构两侧的隐藏空位，或文本开头（回格）/文本结尾（Delete）时，方向上的算符和内部结构一并删除；纯算符文本（整段都是 `+`、`-` 等字符）也只删字符本身。
- 在算符**任意格位（分子分母、上下限、被积函数、角标底数/上下标、被开方数、矩阵单元格等）的最前方**按 `Backspace`，会删除整个算符，并用该格位的内容原地替换。例如 `∑` 求和项里的 `i^2` 会在回格后变成公式 `i^2`；空方框在最前方按回格则整个算符被删除。结构内部的固定字符（如微分的 `d`）属于算符本身，不随内容一起替换；文本中间按回格仍只删一个字符，不会触发拆分。被回格掉的算符如果插在某个**必填格子**（被积函数、求和项、分子分母、矩阵单元格等）里，回格后外层格子的方框要保留（只有根行才塌缩成隐藏空位）：`model.apply_structure_unwrap(plan, root)` 按「父槽位是不是根行」决定插回空位的 `free` 标志，`normalize_free_boundaries()` 再兜底——非根行槽位不允许只剩隐藏空位。网页版同名函数对应。
- 文本内部按回格 / Delete 只删一个字符。光标在文本边界处按 `←` / `→` 会先进入同一行里紧挨着的相邻结构，不会跳过结构跑到别的方框里。
- 回格时如果光标前方没有可删内容、且光标不在算符内部（只在根行 / 行内输入位置这类情况），会先像按一次 `←` 那样左移一步（可跨结构），再重试一次删除；左移没有发生（已经在公式最前面）就不再重试。算符内部不触发这条规则，避免和「格位最前方拆掉整个算符」「删除相邻结构」冲突。实现在 `app.py` 的 `_on_backspace()` / `_backspace_after_move_left()`，网页版 `controller.js` 同名方法对应。
- 删除后若出现连续隐藏空位，会自动收缩为单个输入位置；结构内部的必填方框不受影响。
- 鼠标拖动选择以画布上可见的**内容**为单位：已填写文本、整个结构。结构在拖动时以整体出现，因此拖到算符上会连同其内部内容一起选中；矩阵单元格按单元格矩形选中。选中后输入会替换选中内容，`Backspace` / `Delete` 会删除选中内容，`←` / `→` 会把光标收拢到一端。
- 拖选的焦点判定分两层：指针还在锚点文字所在这一行的纵向范围里时，锚点所在格位的**外层结构**不参与焦点判定（`app.py` 的 `_anchor_row_exclusions()`），所以在 `dx^2/dx` 的分子里拖选只会选中 `x^2`，不会顺带选到分母的 `x`；指针离开这一行后再拖到算符上，仍然整体选中该结构（冒烟测试与网页版 parity 测试都断言了这两种行为）。网页版 `controller.js` 的同名方法与之对应。
- 拖动选中内容后插入带方框的结构（工具栏结构按钮、「更多符号」→「角标」「顶标」、矩阵/向量）时，新结构替换选中内容，并把选中内容整体放进该结构的**主要方框**（`model.py` 的 `main_slot()`：积分→被积函数、根式→被开方数、分式/微分→分子、求和→求和项、角标→底数、顶标→内容、矩阵→第一个单元格）。整体选中的结构连同内部内容一起移动且只移动一次；文本只移动被选中的字符，未选中的部分留在原处（必要时拆成前后两段）；空方框不参与移动。实现是 `model.py` 的 `replace_selection_with_node()`，网页版 `model.js` / `controller.js` 同名方法与之对应。
- 空方框（结构规定的必填位置）和隐藏空位不是内容：它们不能作为拖选起点，也不会被拖选删除；删除选择时只会删掉文字和结构，结构被删时它的方框随结构一起消失。拖动过程中鼠标停在空方框上时，选择不会扩展到它所属的结构。
- 选中的方框和结构内部方框都改用选中底色绘制，不会被方框本身的颜色盖住；**光标停在被选中的方框里时也保持选中底色**，只用双线边框标示“正在编辑”。在已选中的内容里按下鼠标会先收拢选择，再开始新的拖选。
- 结构左右两侧的隐藏位置会自动生成；若该侧已有可编辑文本或方框则直接复用，不重复生成。用 `←` / `→` 可在结构内部位置和相邻隐藏位置之间切换。
- `↑` / `↓` 只在多行结构内部切换格位，目标格位按 `model.py` 的 `vertical_slot_neighbors()` 里**预先写死**的表决定（分子↔分母、下限↔上限、求和项/被积函数/积分变量→上下限、角标底数↔上/下标、根指数↔被开方数、矩阵同一列上下行）。不是实时几何判定，与字号、行高、内容多少无关；表里没登记该方向就停在原地，不会向外层结构冒泡，也不会退化成阅读顺序切换。有选择时先收拢选择。新增多行结构要在该函数里补登记，否则 `↑` / `↓` 在它的格位里不起作用。
- 矩阵和向量插入后尺寸固定，可先在菜单中选好尺寸；单元格内可以继续嵌套结构。
- Markdown 输出为多行公式；如果目标平台只支持行内，可以后续增加输出格式切换。

### 源码框双向编辑（latex_parse.py）

- 源码框是**可编辑输入框**，不只是输出：`latex_parse.parse_source()` 把源码解析回公式树，`app.py` 用 `_apply_source_edit()` 替换 `root_slot`。它是 `model.serialize_item()` 的逆过程，只覆盖编辑器自己导出的封闭子集 + 少量宽容写法。
- **触发时机**：只在离开源码框时解析——`<FocusOut>`、顶层窗口的 `<Button-1>`（`_on_any_click`，因为点击预览画布/标签不会产生 FocusOut）、`Ctrl+Enter`（`_on_source_apply`）；`Esc`（`_on_source_revert`）放弃修改。**不做逐字实时解析**：解析失败要保留画布，实时解析会让打字过程反复报错。
- **源码永远是含 `□` 的完整代码**：`_formula_source()` 返回 `(源码, 是否可复制)`，`□` 来自未填的 `Placeholder`。复制按钮只由「是否填满」决定，不再用「源码是否为空」判断。这一条修改了旧行为（以前有方框时源码为空串）。
- **回写仲裁**：源码框有焦点时 `_sync_markdown_source()` 不回写，避免抢光标；`_write_source()` 还会跳过内容相同的写回，并用 `_source_updating` 屏蔽程序回写触发的 `<<Modified>>`（脏标记只由用户输入设置）。因此「应用后源码框仍可能是用户手写形式」，下一次画布编辑时才被规范化。
- **解析失败**：抛 `ParseError`（带字符位置），画布保持不变、用户输入留在框里、状态栏显示 `danger` 提示。
- **规范化漂移是设计允许的**：`x^2 → {x}^{2}`、`\int_0^1` 补花括号、`\cdot` 两侧空格被命令尾随空格吸收、`\frac{dx}{dy}` 识别成微分并在变量上去掉 `\mathrm`。往返不变量只保证「对编辑器自己导出的规范源码，`serialize(parse(s)) == s`」。
- **字面 `^` / `_` 文本会被升级成角标结构**：画布允许把 `i^2` 当纯字符存着，但它在源码里与角标结构不可区分，导回来会变成结构。只保证「规范化一次之后再往返稳定」，所以无效写法要求一次幂等。
- **空格处理**：命令（含 `\sum` / `\int` / `\frac` 等结构参数之后）后的**一个**空格会被吃掉，其余空格作为文本保留；矩阵单元格首尾空格会被裁掉（序列化在 `&` / `\\` 两侧插了空格）。
- **子集边界**：`\left` / `\right` / `\text{}` / `\begin{aligned}` / 宏包等一律报错而不是塞成文本（否则画布被污染、二次导出丢内容）；源码里出现 `$` 直接报错（多半是整篇 Markdown 被粘进来，本项目只编辑单条公式）。
- 结构命令按**最长匹配**识别（`\not\subset` 不能被 `\not` 截断，`\infty` 不能被 `\in` 截断）；`^{\prime}` / `^{\prime\prime}` 特判还原成 `′` / `″` 文本，否则会变成嵌套角标。

## 代码结构

- 按槽位递归的遍历（方框统计、`Tab` / 方向键切换、首格定位、选择范围）统一由 `model.py` 的 `child_slots()` 驱动：新增结构只登记一次，`iter_placeholders` / `iter_targets` / `first_placeholder_in_node` 会自动生效，不用再改遍历代码。
- 结构的画布布局由 `layout.py` 顶部的 `_STRUCTURE_LAYOUT`（结构类型 → `_layout_*` 方法名）分派，新增结构在那里补一条并写对应 `_layout_*` 方法。
- 主画布和矩阵预览共用 `LayoutEngine._fit_layout()` 自动缩放；字号序列分别是 `config.AUTO_FIT_SIZES` 与 `config.PREVIEW_FIT_SIZES`。

## 网页版（web/）

- 网页版是**完整移植**，不是只读预览：`web/src/` 按 `config.js` / `model.js` / `latex_parse.js` / `layout.js` / `controller.js` / `ui.js` 对应桌面版分层，函数名与 Python 保持一致，方便两边对照（`parse_source` → `parseFormulaSource`，`ParseError` → `ParseSourceError`；`build.mjs` 的内联顺序也按这个顺序）。
- 源码框在网页版是 `<textarea id="markdown">`：`ui.js` 用 `input` 事件标脏、`blur` / 文档级 capture 阶段 `mousedown` / `Ctrl+Enter` 调 `app.apply_source_edit()`，`Esc` 调 `revertSourceEdit()`；`host.syncMarkdown(source, ready)` 里 `ready` 只决定复制按钮，且 `document.activeElement === markdownEl` 时不回写。
- `node web/build.mjs` 把 `web/src/*.js` 内联进 `web/index.template.html`，生成单文件 `web/formula_editor.html`；这个产物才是交付物，双击即可用，不需要服务器。
- 画布字体仍用系统字体 Cambria + Segoe UI Symbol，`layout.js` 的常量与 `layout.py` 一一对应；改布局时两边要一起改。
- 预览用 KaTeX，**默认随构建内联，不依赖 CDN**：`web/vendor/katex/` 放 KaTeX 0.16.11 的 `katex.min.js` / `katex.min.css` / `fonts/*.woff2`，`build.mjs` 把每个 `@font-face` 的 woff2 换成 `data:font/woff2;base64,…`（丢弃 woff / ttf 备用项），并在 `katex.min.js` 末尾追加 `window.__KATEX_INLINE__ = 版本号`。`ui.js` 的 `ensureKatex()` 见到 `window.katex` 或 `window.__KATEX_INLINE__` 就直接用内联副本，**只有** `--no-katex` 瘦身产物才回退 CDN 加载（`script[data-katex]` 那套逻辑只服务这条路径）。升级 KaTeX 覆盖 `web/vendor/katex/` 里的 dist 资产再构建即可。
- `dom_test.js` 会从产物里取出内联脚本和字体，在假 DOM 里真正渲染求和 / 矩阵 / n 次根 / 微分 / 顶标，并断言预览区里出现 `.katex` 节点，所以「内联资产损坏」这类问题会直接被测试抓住。
- 内联脚本都带 id：模板里是 `<style id="katex-style">`、`<script id="katex-js">`、`<script id="app-js">`。两个测试脚本必须按 `id="app-js"` 取应用代码，**不能**再用贪婪的 `<script>([\s\S]*)</script>`（会把内联 KaTeX 也塞进假 DOM 执行）。
- 桌面版矩阵预览的自绘分支在网页版不需要，矩阵直接交给 KaTeX。
- 网页版没有 matplotlib mathtext 的限制，但行为要对齐桌面版：修改 `model.py` / `app.py` 的编辑规则后，必须同步 `web/src/model.js` / `controller.js`，并跑 `parity_test.js` 验证。

## 修改新功能时要动的所有位置
新结构要动：`model.py`（节点 dataclass + `Element` 联合 + `child_slots()` + 工厂与 `make_template` + `serialize_item()` + `main_slot()`，多行结构再补 `vertical_slot_neighbors()`）、`latex_parse.py`（对应的 `parse_*` 分支，否则源码框导不回来）、`layout.py`（`_STRUCTURE_LAYOUT` 分派表 + `_layout_*`）、`config.py`（`TEMPLATE_LABELS` 与面板分组）、`ui.py`（按钮 / 菜单入口），以及 `web/src/` 的四个同名文件。

新符号 2 处：`config.SYMBOL_LATEX` 补 `字形: LaTeX 命令`，再把字形加进 `SYMBOL_GROUPS` 对应分类（长分类可写成 `(子菜单名, 符号元组)` 收进级联子菜单）；`SYMBOL_FONT_CHARS` / `PLAIN_OPERATOR_CHARS` 由符号表自动派生，不用手改。

新顶标 4 处：`config.ACCENT_LATEX`（导出命令）、`layout.LayoutEngine.ACCENT_GLYPHS`（画布字形，空串表示画横线）、`config.TEMPLATE_LABELS`（状态栏名称）、`config.TEMPLATE_GROUPS` 的「顶标」菜单。

## 文档同步
改AI需要知晓的内容后更新此文档；README 只保留面向用户的操作说明与示例。中文 UTF-8。

## 验收

冒烟测试 PASS + 新增符号有 SYMBOL_LATEX 映射且 mathtext 可渲染。冒烟测试按功能分组（`smoke.py` 的 `_smoke_*` 方法），新功能在对应分组里补断言，失败时方法名直接指出能力范围。

改源码解析时额外要求两条不变量（`smoke.py` 的 `_smoke_source_edit` 与 `parity_test.js` 第 20 组都断言）：编辑器自己导出的规范源码必须 `serialize(parse(s)) == s`；任何输入规范化一次之后再往返必须稳定（幂等）。
