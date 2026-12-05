# -*- coding: utf-8 -*-
"""LaTeX 源码解析：把源码框里的公式还原成公式树。

与 ``model.serialize_item`` 互逆，只覆盖编辑器自己导出的那个**封闭子集**：

- 求和 ``\\sum_{}^{}``、积分 ``\\int_{}^{} …\\,\\mathrm{d}``、分式 ``\\frac{}{}``；
- 角标 ``{}^{}``、``{}_{}``、``{}_{}^{}``、顶标 ``\\hat{}`` 等 9 个命令；
- 开方 ``\\sqrt{}`` / ``\\sqrt[]{}``、矩阵 ``\\begin{pmatrix}…\\end{pmatrix}``；
- ``\\mathrm{}`` 正体文本、符号表里的单字符命令、空方框 ``□``。

在封闭子集之外只多认几种**宽容写法**（不加大括号的 ``x^2``、直接写成
``\\frac{dx}{dy}`` 的微分），超出范围一律抛 ``ParseError``，由调用方保留
画布不动——绝不把不认识的内容塞进文本，否则画布被污染后二次导出会丢内容。

纯逻辑层：不 import Tkinter。
"""
from __future__ import annotations

from typing import Optional

from .config import ACCENT_LATEX, PLACEHOLDER, SYMBOL_LATEX
from .model import (
    AccentNode,
    Element,
    FractionNode,
    IntegralNode,
    MatrixNode,
    Placeholder,
    RootNode,
    Slot,
    SubSuperscriptNode,
    SubscriptNode,
    SumNode,
    SuperscriptNode,
    TextRun,
    child_slots,
    strip_math_delimiters,
)


class ParseError(ValueError):
    """源码无法还原成公式树；``position`` 是出错处在源码里的字符下标。"""

    def __init__(self, message: str, position: int = 0) -> None:
        super().__init__(message)
        self.message = message
        self.position = max(0, position)

    def __str__(self) -> str:  # pragma: no cover - 只用于状态栏文案
        return f"{self.message}（第 {self.position + 1} 个字符附近）"


# -- 反向表 -------------------------------------------------------------------
# SYMBOL_LATEX 的值都是命令字符串（少数带尾随空格，避免和后面的字母粘连）：
# 这里反转成「命令 -> 字形」，并记住是否需要吃掉一个尾随空格。

COMMAND_GLYPHS: dict[str, tuple[str, bool]] = {}
for _glyph, _latex in SYMBOL_LATEX.items():
    _text = _latex.strip()
    if not _text.startswith("\\"):
        # ``^{\prime}`` 这类不是命令，交给角标解析的撇号特判处理。
        continue
    # 值带尾随空格的命令（``\cdot `` 等）在解析时要吃掉后面那一个空格，
    # 否则空格会变成多余的文本块，导出时多出一个空格。
    COMMAND_GLYPHS[_text] = (_glyph, _latex != _latex.rstrip())

ACCENT_MARKS = {latex: mark for mark, latex in ACCENT_LATEX.items()}

# 结构类命令：解析器直接展开成公式树，不当作字符。
STRUCTURE_COMMANDS = (
    r"\frac",
    r"\sqrt",
    r"\sum",
    r"\int",
    r"\mathrm",
    r"\begin",
    r"\end",
    r"\,",  # 积分里的细空格分隔符
    r"\\",  # 矩阵换行
    r"\{",
    r"\}",
    r"\prime",  # 画布上的 ′ / ″，导出成 ^{\prime}
    r"\left",
    r"\right",
)

# 需要按「最长匹配」找命令：``\not\subset`` 不能被 ``\not`` 截断，
# ``\infty`` 也不能被 ``\in`` 截断。
KNOWN_COMMANDS = sorted(
    set(COMMAND_GLYPHS) | set(ACCENT_MARKS) | set(STRUCTURE_COMMANDS),
    key=len,
    reverse=True,
)

# 撇号：画布上的 ``′`` / ``″`` 导出为 ``^{\prime}`` / ``^{\prime\prime}``，
# 解析时要能还原回文本，否则会退化成「上角标里套 \prime」并反复嵌套。
PRIME_CHARS = ("′", "″")

MATRIX_NAMES = ("pmatrix", "bmatrix", "vmatrix", "matrix")


def _prime_text(count: int) -> str:
    """把 n 个 ``\\prime`` 还原成画布上的撇号字符。"""
    if count <= 0:
        return ""
    if count == 1:
        return "′"
    if count == 2:
        return "″"
    return "′" * count


def _prime_count(items: list[Element]) -> Optional[int]:
    """全是撇号时返回个数，否则返回 None。"""
    total = 0
    for item in items:
        if not (isinstance(item, TextRun) and item.editable):
            return None
        if not item.text or any(char not in PRIME_CHARS for char in item.text):
            return None
        total += item.text.count("′") + item.text.count("″") * 2
    return total or None


# -- 槽位装配 ----------------------------------------------------------------


def _merge_text_runs(items: list[Element]) -> list[Element]:
    """合并相邻、正体属性一致的可编辑文本，还原出画布上的一个文本块。"""
    merged: list[Element] = []
    for item in items:
        if (
            isinstance(item, TextRun)
            and merged
            and isinstance(merged[-1], TextRun)
            and merged[-1].editable == item.editable
            and merged[-1].upright == item.upright
            and not merged[-1].free
        ):
            merged[-1].text += item.text
            continue
        merged.append(item)
    return merged


def _slot(items: list[Element], role: str, row: bool = False) -> Slot:
    """结构内部的格位：为空时补一个必填方框，与 ``model.new_slot`` 一致。"""
    return Slot(_merge_text_runs(items) or [Placeholder()], role=role, row=row)


def _trim_edges(items: list[Element]) -> list[Element]:
    """去掉文本块首尾的空格：序列化在矩阵的 ``&`` / ``\\\\`` 两侧会插入空格。"""
    if items and isinstance(items[0], TextRun) and items[0].editable:
        items[0].text = items[0].text.lstrip()
        if not items[0].text:
            items.pop(0)
    if items and isinstance(items[-1], TextRun) and items[-1].editable:
        items[-1].text = items[-1].text.rstrip()
        if not items[-1].text:
            items.pop()
    return items


def _set_upright(items: list[Element]) -> None:
    """``\\mathrm{}`` 里的内容一律按正体文本绘制。"""

    def walk(entries: list[Element]) -> None:
        for entry in entries:
            if isinstance(entry, TextRun) and entry.editable:
                entry.upright = True
            for child in child_slots(entry):
                walk(child.items)

    walk(items)


def _split_leading_d(items: list[Element]) -> Optional[list[Element]]:
    """把首项的 ``d`` 拆出去，返回剩余内容（微分结构用）；首项不是 d 时返回 None。"""
    if not items or not isinstance(items[0], TextRun):
        return None
    first = items[0]
    if not first.editable or not first.text.startswith("d"):
        return None
    rest = first.text[1:]
    remainder: list[Element] = []
    if rest:
        # 规范形式里变量是普通（斜体）文本，这里跟着还原，保证二次导出稳定。
        remainder.append(TextRun(rest))
    remainder.extend(items[1:])
    return remainder


# -- 解析器 -------------------------------------------------------------------


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0
        self.length = len(text)
        self.stop_extra = ""
        self.stop_at_differential = False

    # -- 基础 ---------------------------------------------------------------
    def error(self, message: str) -> "ParseError":
        raise ParseError(message, self.pos)

    def eof(self) -> bool:
        return self.pos >= self.length

    def peek(self) -> str:
        return self.text[self.pos] if self.pos < self.length else ""

    def starts_with(self, token: str) -> bool:
        return self.text.startswith(token, self.pos)

    def advance(self, count: int = 1) -> None:
        self.pos += count

    def consume_space(self) -> None:
        """吃掉序列化在结构参数之间插入的那一个空格（固定一个，不贪多）。"""
        if self.peek() == " ":
            self.pos += 1

    def at_boundary(self) -> bool:
        char = self.peek()
        if not char:
            return True
        if char in "}&":
            return True
        if char in self.stop_extra:
            return True
        if char == "\\" and (self.starts_with("\\\\") or self.starts_with("\\end{")):
            return True
        if self.stop_at_differential and (
            self.starts_with("\\,") or self.starts_with("\\mathrm{d")
        ):
            return True
        return False

    # -- 序列 ---------------------------------------------------------------
    def parse_items(self, extra_stop: str = "") -> list[Element]:
        saved_extra = self.stop_extra
        self.stop_extra = extra_stop
        try:
            items: list[Element] = []
            while not self.eof() and not self.at_boundary():
                char = self.peek()
                if char in "^_":
                    self.parse_script(items)
                elif char == "{":
                    self.attach_group(items)
                else:
                    self.parse_atom(items)
            return items
        finally:
            self.stop_extra = saved_extra

    def parse_group_items(self) -> list[Element]:
        """解析 ``{ … }``：返回大括号里的内容（不装配成槽位）。"""
        if self.peek() != "{":
            self.error("缺少左花括号 {")
        self.advance()
        items = self.parse_items()
        if self.peek() != "}":
            self.error("缺少右花括号 }")
        self.advance()
        return items

    def parse_required_group(self, role: str) -> list[Element]:
        self.consume_space()
        if self.peek() != "{":
            self.error(f"{role}需要用花括号括起来")
        return self.parse_group_items()

    def attach_group(self, items: list[Element]) -> None:
        """``{…}`` 既是分组也可以当角标底数：紧跟 ``^`` / ``_`` 时整组当底数。"""
        group = self.parse_group_items()
        if self.peek() in ("^", "_"):
            self.append_script(items, group)
            return
        items.extend(group)

    # -- 文本与命令 ---------------------------------------------------------
    def append_text(self, items: list[Element], text: str, upright: bool = False) -> None:
        """续写文本：能并进上一个文本块就并，避免切出很多碎片。"""
        if not text:
            return
        last = items[-1] if items else None
        if (
            isinstance(last, TextRun)
            and last.editable
            and last.upright == upright
            and not last.free
        ):
            last.text += text
            return
        items.append(TextRun(text, upright=upright))

    def append_prime_text(self, items: list[Element], count: int) -> None:
        """撇号并回前面的文本块；没有可并的就单独成块。"""
        text = _prime_text(count)
        if items and isinstance(items[-1], TextRun) and items[-1].editable:
            items[-1].text += text
            return
        items.append(TextRun(text))

    def parse_atom(self, items: list[Element]) -> None:
        char = self.peek()
        if char == "\\":
            self.parse_command(items)
            return
        if char == PLACEHOLDER:
            self.advance()
            items.append(Placeholder())
            return
        start = self.pos
        while not self.eof():
            char = self.peek()
            if char == "\\" or char in "{}&^_":
                break
            if char == PLACEHOLDER or char in self.stop_extra:
                break
            if char in ("^", "_"):
                break
            self.advance()
        if self.pos == start:
            self.error(f"无法识别的内容「{char}」")
        self.append_text(items, self.text[start:self.pos])

    def match_command(self) -> Optional[str]:
        for name in KNOWN_COMMANDS:
            if self.starts_with(name):
                return name
        return None

    def parse_command(self, items: list[Element]) -> None:
        name = self.match_command()
        if name is None:
            start = self.pos
            # 读一个完整命令名用于报错信息。
            index = self.pos + 1
            while index < self.length and self.text[index].isalpha():
                index += 1
            unknown = self.text[start:max(index, start + 2)]
            self.error(f"暂不支持的命令 {unknown}")
        self.advance(len(name))

        if name == r"\frac":
            items.append(self.parse_fraction())
            return
        if name == r"\sum":
            items.append(self.parse_sum())
            return
        if name == r"\int":
            items.append(self.parse_integral())
            return
        if name == r"\sqrt":
            items.append(self.parse_root())
            return
        if name == r"\mathrm":
            group = self.parse_required_group("正体文本")
            _set_upright(group)
            items.extend(group)
            return
        if name == r"\begin":
            items.append(self.parse_environment())
            return
        if name == r"\end":
            self.error("多余的 \\end")
        if name in ACCENT_MARKS:
            mark = ACCENT_MARKS[name]
            body = self.parse_required_group("顶标内容")
            items.append(AccentNode(body=_slot(body, "顶标内容"), mark=mark))
            return
        if name == r"\,":
            # 细空格：只作分隔符，不产生内容。
            self.consume_space()
            return
        if name == r"\prime":
            self.append_prime_text(items, 1)
            return
        if name in (r"\{", r"\}"):
            self.append_text(items, name[1:])
            return
        if name in (r"\left", r"\right"):
            self.error("暂不支持 \\left / \\right 定界符")

        glyph, eats_space = COMMAND_GLYPHS[name]
        self.append_text(items, glyph)
        if eats_space:
            self.consume_space()

    # -- 角标 ---------------------------------------------------------------
    def parse_script_argument(self) -> list[Element]:
        if self.eof():
            self.error("角标缺少内容")
        if self.peek() == "{":
            return self.parse_group_items()
        if self.at_boundary():
            self.error("角标缺少内容")
        return self.parse_single_atom()

    def parse_single_atom(self) -> list[Element]:
        """没有大括号时，LaTeX 的角标只取一个字符（或一条命令）。"""
        items: list[Element] = []
        char = self.peek()
        if char == "\\":
            self.parse_command(items)
            return items
        if char == PLACEHOLDER:
            self.advance()
            items.append(Placeholder())
            return items
        if char in "{}&^_]":
            self.error("角标缺少内容")
        self.advance()
        self.append_text(items, char)
        return items

    def parse_script(self, items: list[Element]) -> None:
        """没有大括号的角标：``x^2`` / ``a_1``，底数取前一个元素。"""
        mark = self.peek()
        self.advance()
        argument = self.parse_script_argument()
        count = _prime_count(argument) if mark == "^" else None
        if count:
            self.append_prime_text(items, count)
            return
        if not items:
            self.error("角标前面缺少底数")
        base_items = self.take_base(items)
        items.append(self.make_script(base_items, mark, argument))

    def append_script(self, items: list[Element], base_items: list[Element]) -> None:
        """``{…}^`` / ``{…}_``：大括号里整组作为底数。"""
        mark = self.peek()
        self.advance()
        argument = self.parse_script_argument()
        count = _prime_count(argument) if mark == "^" else None
        if count:
            items.extend(base_items)
            self.append_prime_text(items, count)
            return
        items.append(self.make_script(base_items, mark, argument))

    def take_base(self, items: list[Element]) -> list[Element]:
        """取前一个元素做底数；多字符文本只拆最后一个字符（与 LaTeX 一致）。"""
        last = items.pop()
        if isinstance(last, TextRun) and last.editable and len(last.text) > 1:
            char = last.text[-1]
            last.text = last.text[:-1]
            items.append(last)
            return [TextRun(char)]
        return [last]

    def make_script(
        self,
        base_items: list[Element],
        mark: str,
        argument: list[Element],
    ) -> Element:
        if len(base_items) == 1:
            node = base_items[0]
            if isinstance(node, SubscriptNode) and mark == "^":
                return SubSuperscriptNode(
                    base=node.base,
                    subscript=node.subscript,
                    superscript=_slot(argument, "上标"),
                )
            if isinstance(node, SuperscriptNode) and mark == "_":
                return SubSuperscriptNode(
                    base=node.base,
                    subscript=_slot(argument, "下标"),
                    superscript=node.exponent,
                )
        base = _slot(base_items, "上标底数" if mark == "^" else "下标底数")
        if mark == "^":
            return SuperscriptNode(base=base, exponent=_slot(argument, "上标"))
        return SubscriptNode(base=base, subscript=_slot(argument, "下标"))

    # -- 结构 ---------------------------------------------------------------
    def parse_fraction(self) -> Element:
        numerator_items = self.parse_required_group("分式的分子")
        denominator_items = self.parse_required_group("分式的分母")
        derivative = self._as_derivative(numerator_items, denominator_items)
        if derivative is not None:
            return derivative
        return FractionNode(
            numerator=_slot(numerator_items, "分子"),
            denominator=_slot(denominator_items, "分母"),
        )

    def _as_derivative(
        self,
        numerator_items: list[Element],
        denominator_items: list[Element],
    ) -> Optional[FractionNode]:
        """``\\frac{\\mathrm{d}x}{\\mathrm{d}y}`` 还原成「微分」结构。

        分子分母都要以 ``d`` 开头、且 ``d`` 后面都还有内容，才认定是微分；
        ``\\frac{d}{d}`` 这类没有变量的写法按普通分式处理，避免凭空多出方框。
        """
        numerator_rest = _split_leading_d(numerator_items)
        denominator_rest = _split_leading_d(denominator_items)
        if not numerator_rest or not denominator_rest:
            return None
        return FractionNode(
            numerator=Slot(
                [TextRun("d", upright=True, editable=False), *_merge_text_runs(numerator_rest)],
                role="微分分子",
                row=True,
            ),
            denominator=Slot(
                [TextRun("d", upright=True, editable=False), *_merge_text_runs(denominator_rest)],
                role="微分分母",
                row=True,
            ),
        )

    def parse_script_group(self, mark: str, role: str) -> list[Element]:
        """``_{…}`` / ``^{…}`` 形式的参数；容忍 ``\\sum_i^n`` 这种不加大括号的写法。"""
        self.consume_space()
        if self.peek() != mark:
            return []
        self.advance()
        self.consume_space()
        if self.peek() == "{":
            return self.parse_group_items()
        if self.at_boundary():
            return []
        return self.parse_script_argument()

    def parse_sum(self) -> Element:
        lower = self.parse_script_group("_", "求和下限")
        upper = self.parse_script_group("^", "求和上限")
        self.consume_space()
        body = self.parse_items()
        return SumNode(
            lower=_slot(lower, "求和下限"),
            upper=_slot(upper, "求和上限"),
            body=_slot(body, "求和项", row=True),
        )

    def parse_integral(self) -> Element:
        lower = self.parse_script_group("_", "积分下限")
        upper = self.parse_script_group("^", "积分上限")
        self.consume_space()

        saved = self.stop_at_differential
        self.stop_at_differential = True
        try:
            body = self.parse_items()
        finally:
            self.stop_at_differential = saved

        var_items = self.consume_differential()

        return IntegralNode(
            lower=_slot(lower, "积分下限"),
            upper=_slot(upper, "积分上限"),
            body=_slot(body, "被积函数", row=True),
            var=_slot(var_items, "积分变量"),
        )

    def consume_differential(self) -> list[Element]:
        """吃掉 ``\\,\\mathrm{d}`` 并返回积分变量部分的内容。"""
        if self.starts_with("\\,"):
            self.advance(2)
        if not self.starts_with("\\mathrm{d"):
            return []
        self.advance(len(r"\mathrm"))
        items = self.parse_group_items()
        rest = _split_leading_d(items)
        if rest is None:
            return []
        return _merge_text_runs(rest) + self.parse_items()

    def parse_root(self) -> Element:
        index_items: Optional[list[Element]] = None
        self.consume_space()
        if self.peek() == "[":
            self.advance()
            index_items = self.parse_items("]")
            if self.peek() != "]":
                self.error("n 次根缺少右中括号 ]")
            self.advance()
        self.consume_space()
        if self.peek() == "{":
            radicand = self.parse_group_items()
        elif self.at_boundary():
            self.error("被开方数不能为空")
        else:
            # 容忍 ``\sqrt x`` / ``\sqrt[3]x``。
            radicand = self.parse_script_argument()
        return RootNode(
            radicand=_slot(radicand, "被开方数"),
            index=None if index_items is None else _slot(index_items, "根指数"),
        )

    def parse_environment(self) -> Element:
        name = self.read_environment_name()
        if name not in MATRIX_NAMES:
            self.error(f"暂不支持环境 {name}")
        rows: list[list[Slot]] = []
        row: list[Slot] = []
        while True:
            cell = self.parse_items()
            row.append(_slot(_trim_edges(cell), "矩阵元素"))
            if self.peek() == "&":
                self.advance()
                self.consume_space()
                continue
            if self.starts_with("\\\\"):
                self.advance(2)
                self.consume_space()
                rows.append(row)
                row = []
                continue
            break
        rows.append(row)
        if not self.starts_with("\\end{"):
            self.error("矩阵缺少 \\end")
        self.advance(len(r"\end"))
        end_name = self.read_environment_name()
        if end_name != name:
            self.error(f"\\begin{{{name}}} 与 \\end{{{end_name}}} 不匹配")
        return MatrixNode(rows=rows)

    def read_environment_name(self) -> str:
        """读取 ``{pmatrix}`` 形式的环境名（``\\begin`` / ``\\end`` 已消费）。"""
        self.consume_space()
        if self.peek() != "{":
            self.error("环境名需要用花括号括起来")
        self.advance()
        start = self.pos
        while not self.eof() and self.peek() != "}":
            self.advance()
        name = self.text[start:self.pos]
        if self.peek() != "}":
            self.error("环境名缺少右花括号 }")
        self.advance()
        return name


def _flatten_source(source: str) -> str:
    """去掉 ``$$`` 包裹并把换行压成空格：画布上的公式是单行的。"""
    text = strip_math_delimiters(source.replace("\r\n", "\n").replace("\r", "\n"))
    return text.replace("\n", " ").replace("\t", " ").strip()


def parse_source(source: str) -> Slot:
    """把源码框里的文本解析成公式树；失败时抛 ``ParseError``。"""
    text = _flatten_source(source)
    if not text:
        return Slot([Placeholder(free=True)], role="公式", row=True)
    if "$" in text:
        # 多半是整篇 Markdown 被粘进来了：这里只编辑单条公式。
        raise ParseError("源码里出现了 $，这里只能编辑单条公式", text.index("$"))

    parser = _Parser(text)
    items = parser.parse_items()
    if not parser.eof():
        parser.error(f"无法识别的内容「{parser.peek()}」")
    if not items:
        return Slot([Placeholder(free=True)], role="公式", row=True)
    return Slot(_merge_text_runs(items), role="公式", row=True)


def roundtrip_ok(source: str) -> bool:
    """自检用：``serialize(parse(source)) == source``。"""
    from .model import serialize_slot

    try:
        tree = parse_source(source)
    except ParseError:
        return False
    return serialize_slot(tree) == source
