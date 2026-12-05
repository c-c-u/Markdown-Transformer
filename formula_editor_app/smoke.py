# -*- coding: utf-8 -*-
"""内置冒烟测试。

``run_smoke_test`` 只是一串按功能分组的断言方法；每组失败时方法名直接指出
出问题的编辑/布局能力，新增功能时在对应分组里补断言即可。
"""
from __future__ import annotations

from types import SimpleNamespace

from .config import ACCENT_LATEX, SELECTION_FILL, SYMBOL_LATEX, iter_panel_glyphs
from .latex_parse import ParseError, parse_source
from .model import (
    AccentNode,
    FractionNode,
    MatrixNode,
    Placeholder,
    Slot,
    SumNode,
    TextRun,
    count_placeholders,
    make_matrix_node,
    make_template,
    normalize_formula,
    normalize_free_boundaries,
    serialize_item,
    serialize_slot,
    serialize_text,
)


class SmokeTestMixin:
    """通过真实窗口操作验证主要编辑、布局、源码和预览功能。"""

    # -- 小工具 ---------------------------------------------------------------

    def _latex(self) -> str:
        """当前公式导出的 LaTeX（已去掉多余的数学环境标记）。"""
        return normalize_formula(serialize_slot(self.root_slot))

    def _render(self) -> None:
        """重排一次画布并让 Tk 处理完事件，保证命中区域是最新的。"""
        self._render_canvas()
        self.root.update()

    def run_smoke_test(self) -> None:
        self.root.update()
        markdown = self._smoke_sum_source_and_preview()
        self._smoke_integral_preview()
        self._smoke_fraction()
        self._smoke_power()
        self._smoke_scripts_and_unwrap()
        self._smoke_accents()
        self._smoke_root_and_matrix()
        self._smoke_symbol_panels()
        self._smoke_left_right_caret()
        self._smoke_vertical_arrows()
        self._smoke_text_edge_input()
        self._smoke_plain_operator_text()
        self._smoke_delete_structures()
        self._smoke_unwrap_at_slot_front()
        self._smoke_text_char_delete()
        self._smoke_operator_char_delete()
        self._smoke_drag_selection()
        self._smoke_empty_box_and_highlights()
        self._smoke_selection_into_main_box()
        self._smoke_source_edit()
        print("SMOKE TEST PASSED")
        print(markdown)

    # -- 各功能分组 -----------------------------------------------------------

    def _smoke_sum_source_and_preview(self) -> str:
        """求和：编辑 → 源码 → 复制按钮 → 预览的完整链路，返回生成的 Markdown。"""
        self.insert_template("sum")
        self._insert_text("i=1")
        self._move_selection(1)
        self._insert_text("n")
        self._move_selection(1)
        self._insert_text("i^2")
        self.root.update()
        assert count_placeholders(self.root_slot) == 0
        latex = self._latex()
        assert latex == r"\sum_{i=1}^{n} i^2", latex
        self._render()
        assert self.canvas.find_all(), "canvas should contain formula items"
        assert self._hit_areas, "formula should contain clickable text areas"
        self._sync_markdown_source()
        result = self.output.get("1.0", "end-1c")
        assert result == "$$\n" + latex + "\n$$", result
        assert self._current_markdown == result
        assert self.copy_button.instate(["!disabled"])
        self._update_output_preview()
        assert self._output_preview_pil is not None, self._output_preview_error
        return result


    def _smoke_integral_preview(self) -> None:
        self.clear_formula()
        self.insert_template("integral")
        for value in ("0", r"\infty", r"e^{-x^2}", "x"):
            self._insert_text(value)
            self._move_selection(1)
        self._render()
        latex = self._latex()
        assert r"\int_{0}^{\infty}" in latex, latex
        self._update_output_preview()


    def _smoke_fraction(self) -> None:
        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("b")
        assert self._latex() == r"\frac{a}{b}"


    def _smoke_power(self) -> None:
        self.clear_formula()
        self.insert_template("power")
        self._insert_text("x")
        self._move_selection(1)
        self._insert_text("2")
        assert self._latex() == "{x}^{2}"
        self._update_output_preview()


    def _smoke_scripts_and_unwrap(self) -> None:
        # 角标：上角标两个空位（底数、上标），下角标两个空位（底数、下标），
        # 上下角标三个空位（底数、下标、上标）。
        self.clear_formula()
        self.insert_template("subscript")
        assert count_placeholders(self.root_slot) == 2
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("n")
        assert self._latex() == "{a}_{n}", self._latex()
        self._render()
        self._update_output_preview()
        assert self._output_preview_pil is not None, self._output_preview_error

        self.clear_formula()
        self.insert_template("sub_sup")
        assert count_placeholders(self.root_slot) == 3
        for value in ("x", "i", "2"):
            self._insert_text(value)
            self._move_selection(1)
        assert self._latex() == "{x}_{i}^{2}", self._latex()
        self._render()
        self._update_output_preview()
        assert self._output_preview_pil is not None, self._output_preview_error

        # 拆掉角标结构：在下角标格位最前方回格，整个角标删除并用该格位内容替换。
        self._set_active(self.root_slot.items[1].subscript, 0, 0)
        self._on_backspace()
        assert self._latex() == "i", (
            "backspace at the front of a subscript should unwrap the script structure"
        )


    def _smoke_accents(self) -> None:
        # 顶标：只有内容一个方框，标记画在内容上方，导出成对应 LaTeX 命令。
        for key, expected in (
            ("hat", r"\hat{x}"),
            ("bar", r"\bar{x}"),
            ("vec", r"\vec{x}"),
            ("overline", r"\overline{x}"),
        ):
            self.clear_formula()
            self.insert_template(key)
            assert count_placeholders(self.root_slot) == 1, key
            self._insert_text("x")
            assert self._latex() == expected, (key, self._latex())
            self._render()
            self._update_output_preview()
            assert self._output_preview_pil is not None, (key, self._output_preview_error)

        # 全部顶标命令都要能被 mathtext 渲染。
        accent_latex = " ".join(
            "a" + command + "{x}b" for command in ACCENT_LATEX.values()
        )
        self._render_latex_image(accent_latex)


    def _smoke_root_and_matrix(self) -> None:
        self.clear_formula()
        self.insert_template("nth_root")
        self._insert_text("x")
        self._move_selection(1)
        self._insert_text("3")
        assert self._latex() == r"\sqrt[3]{x}"

        self.clear_formula()
        self.insert_matrix(2, 2)
        for value in ("1", "2", "3", "4"):
            self._insert_text(value)
            self._move_selection(1)
        matrix_latex = self._latex()
        assert r"\begin{pmatrix}" in matrix_latex, matrix_latex
        self._render()
        self._update_output_preview()
        assert self._output_preview_custom, "matrix preview should use canvas renderer"
        assert self.output_preview_canvas.find_all(), "matrix preview should be drawn"


    def _smoke_symbol_panels(self) -> None:
        self.clear_formula()
        self.insert_symbol("·")
        self._insert_text("a")
        assert r"\cdot" in self._latex()

        # 分类符号面板：每个分类菜单里的符号都能插入并导出为 LaTeX 命令。
        for glyph, expected in (
            ("÷", r"\div"),
            ("∉", r"\notin"),
            ("ℕ", r"\mathbb{N}"),
            ("∬", r"\iint"),
            ("′", r"\prime"),
            ("α", r"\alpha"),
            ("Ω", r"\Omega"),
            ("⇔", r"\Leftrightarrow"),
        ):
            self.clear_formula()
            self.insert_symbol(glyph)
            self._render()
            latex = self._latex()
            assert expected in latex, (glyph, latex)
            assert self.canvas.find_all(), f"符号 {glyph} 应该绘制到画布上"

        # 面板里的每个符号都必须有 LaTeX 映射（ASCII 四则运算原样进 LaTeX，不需要映射）。
        unmapped = [
            glyph
            for glyph in iter_panel_glyphs()
            if not glyph.isascii() and glyph not in SYMBOL_LATEX
        ]
        assert not unmapped, f"这些面板符号缺少 LaTeX 映射: {unmapped}"

        # 每个面板符号的 LaTeX 都必须是 mathtext 能渲染的，否则输出区会报错。
        symbol_latex = " ".join(
            "a" + serialize_text(glyph) + "b" for glyph in SYMBOL_LATEX
        )
        try:
            self._render_latex_image(symbol_latex)
        except Exception as exc:  # noqa: BLE001
            broken = [
                glyph
                for glyph in SYMBOL_LATEX
                if not self._can_render("a" + serialize_text(glyph) + "b")
            ]
            raise AssertionError(f"这些符号无法被 mathtext 渲染: {broken}") from exc


    def _can_render(self, latex: str) -> bool:
        try:
            self._render_latex_image(latex)
        except Exception:  # noqa: BLE001
            return False
        return True


    def _smoke_left_right_caret(self) -> None:
        self.clear_formula()
        self.insert_matrix(1, 2)
        first_cell = self.active_slot
        self._move_caret(1)
        assert self.active_slot is not first_cell, (
            "right arrow should cross to the next input box"
        )
        self._move_caret(-1)
        assert self.active_slot is first_cell, "left arrow should cross back"


    def _smoke_vertical_arrows(self) -> None:
        # ↑/↓：多行结构内部按预先写死的格位表切换到上/下方最近的格位；
        # 算符没有登记该方向（分式分子按 ↑、顶标、根行）时停在原地。
        assert self.canvas.bind("<Up>") and self.canvas.bind("<Down>"), (
            "up/down arrows must be bound on the canvas"
        )

        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("b")
        fraction = self.root_slot.items[1]
        self._set_active(fraction.denominator, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is fraction.numerator, (
            "up arrow in the denominator should go to the numerator"
        )
        self._move_caret_vertical(1)
        assert self.active_slot is fraction.denominator, (
            "down arrow in the numerator should go to the denominator"
        )
        self._set_active(fraction.numerator, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is fraction.numerator, (
            "up arrow above the numerator must stay inside the fraction"
        )

        self.clear_formula()
        self.insert_template("sum")
        for value in ("i=1", "n", "i^2"):
            self._insert_text(value)
            self._move_selection(1)
        sum_node = self.root_slot.items[1]
        self._set_active(sum_node.lower, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is sum_node.upper, (
            "up arrow in the lower limit should go to the upper limit"
        )
        self._move_caret_vertical(1)
        assert self.active_slot is sum_node.lower, (
            "down arrow in the upper limit should go to the lower limit"
        )
        self._set_active(sum_node.body, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is sum_node.upper, (
            "up arrow in the summand should go to the upper limit"
        )
        self._move_caret_vertical(1)
        assert self.active_slot is sum_node.lower, (
            "down arrow in the summand should go to the lower limit"
        )

        self.clear_formula()
        self.insert_template("integral")
        for value in ("0", "n", "x", "x"):
            self._insert_text(value)
            self._move_selection(1)
        integral = self.root_slot.items[1]
        self._set_active(integral.lower, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is integral.upper, (
            "up arrow in the integral lower limit should go to the upper limit"
        )
        self._set_active(integral.upper, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is integral.upper, (
            "up arrow above the integral upper limit must stay put"
        )
        self._set_active(integral.var, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is integral.upper, (
            "up arrow in the integration variable should go to the upper limit"
        )

        self.clear_formula()
        self.insert_template("sub_sup")
        subsup = self.root_slot.items[1]
        self._set_active(subsup.base, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is subsup.superscript, (
            "up arrow on the script base should go to the superscript"
        )
        self._move_caret_vertical(1)
        assert self.active_slot is subsup.base, (
            "down arrow in the superscript should go back to the base"
        )
        self._move_caret_vertical(1)
        assert self.active_slot is subsup.subscript, (
            "down arrow on the script base should go to the subscript"
        )
        self._move_caret_vertical(-1)
        assert self.active_slot is subsup.base, (
            "up arrow in the subscript should go back to the base"
        )

        self.clear_formula()
        self.insert_template("nth_root")
        root_node = self.root_slot.items[1]
        self._set_active(root_node.radicand, 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is root_node.index, (
            "up arrow in the radicand should go to the root index"
        )

        self.clear_formula()
        self.insert_matrix(2, 2)
        matrix = self.root_slot.items[1]
        self._set_active(matrix.rows[1][0], 0, 0)
        self._move_caret_vertical(-1)
        assert self.active_slot is matrix.rows[0][0], (
            "up arrow in a matrix cell should go to the same column above"
        )
        self._move_caret_vertical(-1)
        assert self.active_slot is matrix.rows[0][0], (
            "up arrow in the top matrix row must stay put"
        )
        self._move_caret_vertical(1)
        assert self.active_slot is matrix.rows[1][0], (
            "down arrow in a matrix cell should go to the same column below"
        )

        self.clear_formula()
        self.insert_template("hat")
        hat = self.root_slot.items[1]
        self._set_active(hat.body, 0, 0)
        self._move_caret_vertical(-1)
        self._move_caret_vertical(1)
        assert self.active_slot is hat.body, (
            "a single-slot accent has no vertical neighbor"
        )

        self.clear_formula()
        self._set_active(self.root_slot, 0, 0)
        self._move_caret_vertical(-1)
        self._move_caret_vertical(1)
        assert self.active_slot is self.root_slot and self.active_index == 0, (
            "the formula root row has no vertical neighbor"
        )


    def _smoke_text_edge_input(self) -> None:
        # 点击文本最右侧应添加一个新的输入位置。
        self.clear_formula()
        self._insert_text("x")
        self._render()
        edge = next(hit for hit in self._hit_areas if hit.kind == "text-edge-right")
        x = int((edge.x1 + edge.x2) / 2)
        y = int((edge.y1 + edge.y2) / 2)
        self._on_canvas_drag_start(SimpleNamespace(x=x, y=y))
        self._on_canvas_drag_end(SimpleNamespace(x=x, y=y))
        self.root.update()
        assert isinstance(self._active_item(), Placeholder), (
            "clicking text edge should add an input"
        )
        self._insert_text("+")
        assert self._latex() == "x+"


    def _smoke_plain_operator_text(self) -> None:
        # 四则运算按字符处理：整段文本不因算符拆成多个结构。
        self.clear_formula()
        self._insert_text("x+2")
        assert self._latex() == "x+2"


    def _smoke_delete_structures(self) -> None:
        # 回格/Delete：删除方向上只有结构时，把结构和内部内容整体删除。
        # 回格只往前看，Delete 只往后看，方向反了不能删到另一侧。
        self.clear_formula()
        self.insert_template("sum")
        for value in ("i=1", "n", "i^2"):
            self._insert_text(value)
            self._move_selection(1)
        self._render()
        # 结构最左侧的空位按回格：左边没有东西，不能删右侧的求和。
        self._set_active(self.root_slot, 0, 0)
        self._on_backspace()
        assert r"\sum" in self._latex(), (
            "backspace at the left edge must not delete the structure on the right"
        )
        # 结构右侧的空位按回格：整体删除左侧的求和。
        self._set_active(self.root_slot, len(self.root_slot.items) - 1, 0)
        self._on_backspace()
        assert self._latex() == "", "backspace should delete the whole structure"

        self.clear_formula()
        self.insert_template("integral")
        for value in ("0", "n", "x", "x"):
            self._insert_text(value)
            self._move_selection(1)
        self._render()
        # 结构左侧的空位按 Delete：整体删除右侧的积分。
        self._set_active(self.root_slot, 0, 0)
        self._on_delete()
        assert self._latex() == "", "delete should remove the whole structure"

        # 回格时前方没有可删内容（光标不在算符里）：先左移一步（像按 ←）再删。
        self.clear_formula()
        self._insert_text("a")
        self._render()
        edge = next(hit for hit in self._hit_areas if hit.kind == "text-edge-right")
        x = int((edge.x1 + edge.x2) / 2)
        y = int((edge.y1 + edge.y2) / 2)
        self._on_canvas_drag_start(SimpleNamespace(x=x, y=y))
        self._on_canvas_drag_end(SimpleNamespace(x=x, y=y))
        assert isinstance(self._active_item(), Placeholder)
        self._on_backspace()
        assert self._latex() == "", (
            "backspace with nothing in front should move left once and delete"
        )

        # 算符内部不触发这条规则：求和项文本后面的输入位置回格既不删内容也不移动光标。
        self.clear_formula()
        self.insert_template("sum")
        for value in ("i=1", "n", "x"):
            self._insert_text(value)
            self._move_selection(1)
        self._render()
        sum_node = self.root_slot.items[1]
        body_edge = next(
            hit
            for hit in self._hit_areas
            if hit.kind == "text-edge-right" and hit.slot is sum_node.body
        )
        x = int((body_edge.x1 + body_edge.x2) / 2)
        y = int((body_edge.y1 + body_edge.y2) / 2)
        self._on_canvas_drag_start(SimpleNamespace(x=x, y=y))
        self._on_canvas_drag_end(SimpleNamespace(x=x, y=y))
        position_before = (self.active_index, self.caret)
        self._on_backspace()
        assert self._latex() == r"\sum_{i=1}^{n} x", self._latex()
        assert (self.active_index, self.caret) == position_before, (
            "inside an operator a no-op backspace must not move the caret"
        )

        # 已经在公式最前面：左移没有发生，回格不删任何内容。
        self.clear_formula()
        self._insert_text("a")
        self._render()
        self._set_active(self.root_slot, 0, 0)
        self._on_backspace()
        assert self._latex() == "a", "backspace at the very start must not move or delete"


    def _smoke_unwrap_at_slot_front(self) -> None:
        # 在算符任意格位最前方按回格：整个算符删除，并用该格位的内容替换。
        self.clear_formula()
        self.insert_template("sum")
        for value in ("i=1", "n", "i^2"):
            self._insert_text(value)
            self._move_selection(1)
        self._set_active(self.root_slot.items[1].body, 0, 0)
        self._on_backspace()
        assert self._latex() == "i^2", (
            "backspace at the front of a box should replace the operator with the box content"
        )

        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("b")
        self._set_active(self.root_slot.items[1].numerator, 0, 0)
        self._on_backspace()
        assert self._latex() == "a", (
            "backspace at the front of the numerator should replace the fraction with it"
        )

        # 结构内部的固定字符（微分的 d）属于算符本身，不随内容一起替换。
        self.clear_formula()
        self.insert_template("derivative")
        derivative_node = self.root_slot.items[1]
        self._set_active(derivative_node.numerator, 1, 0)
        self._on_backspace()
        assert self._latex() == "", (
            "unwrapping the derivative must not keep the fixed d"
        )

        # 在结构内部的必填格子里插入顶标、再把顶标回格掉：外层格子的方框要保留。
        self.clear_formula()
        self.insert_template("integral")
        integral_node = self.root_slot.items[1]
        self._set_active(integral_node.body, 0, 0)
        self.insert_template("hat")
        self._set_active(integral_node.body.items[1].body, 0, 0)
        self._on_backspace()
        assert self._latex() == r"\int_{□}^{□} □\,\mathrm{d}□", self._latex()
        assert count_placeholders(self.root_slot) == 4, count_placeholders(
            self.root_slot
        )

        self.clear_formula()
        self.insert_template("sum")
        sum_node = self.root_slot.items[1]
        self._set_active(sum_node.body, 0, 0)
        self.insert_template("hat")
        self._set_active(sum_node.body.items[1].body, 0, 0)
        self._on_backspace()
        assert self._latex() == r"\sum_{□}^{□} □", self._latex()
        assert count_placeholders(self.root_slot) == 3

        self.clear_formula()
        self.insert_template("derivative")
        derivative_node = self.root_slot.items[1]
        self._set_active(derivative_node.numerator, 1, 0)
        self.insert_template("hat")
        self._set_active(derivative_node.numerator.items[2].body, 0, 0)
        self._on_backspace()
        assert self._latex() == r"\frac{\mathrm{d}□}{\mathrm{d}□}", self._latex()
        assert count_placeholders(self.root_slot) == 2

        self.clear_formula()
        self.insert_matrix(2, 2)
        self.insert_template("hat")
        matrix_node = self.root_slot.items[1]
        self._set_active(matrix_node.rows[0][0].items[1].body, 0, 0)
        self._on_backspace()
        assert self._latex() == (
            r"\begin{pmatrix} □ & □ \\ □ & □ \end{pmatrix}"
        ), self._latex()
        assert count_placeholders(self.root_slot) == 4

        # 同一条规则的其他入口：选中顶标后按 Delete、或在顶标右侧的隐藏位置回格，
        # 外层格子的方框同样要保留。
        self.clear_formula()
        self.insert_template("integral")
        integral_node = self.root_slot.items[1]
        self._set_active(integral_node.body, 0, 0)
        self.insert_template("hat")
        self._render()
        segments = self._collect_segments()
        hat_segment = next(s for s in segments if isinstance(s.item, AccentNode))
        self._collapse_selection()
        self._selection_segments = segments
        hat_position = segments.index(hat_segment)
        self._selection_anchor = (hat_position, 0)
        self._selection_focus = (hat_position, 0)
        self._on_delete()
        assert self._latex() == r"\int_{□}^{□} □\,\mathrm{d}□", self._latex()
        assert count_placeholders(self.root_slot) == 4

        self.clear_formula()
        self.insert_template("integral")
        integral_node = self.root_slot.items[1]
        self._set_active(integral_node.body, 0, 0)
        self.insert_template("hat")
        self._set_active(integral_node.body, 2, 0)
        self._on_backspace()
        assert self._latex() == r"\int_{□}^{□} □\,\mathrm{d}□", self._latex()
        assert count_placeholders(self.root_slot) == 4

        # 同时选中分子和分母的内容再整体删除/替换：两个必填格子的方框都要回来。
        def select_numerator_and_denominator() -> None:
            self._render()
            segments = self._collect_segments()
            numerator_segment = next(
                s for s in segments
                if isinstance(s.item, TextRun) and s.item.text == "a"
            )
            denominator_segment = next(
                s for s in segments
                if isinstance(s.item, TextRun) and s.item.text == "b"
            )
            self._collapse_selection()
            self._selection_segments = segments
            self._selection_anchor = (segments.index(numerator_segment), 0)
            self._selection_focus = (
                segments.index(denominator_segment),
                len(denominator_segment.item.text),
            )

        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("b")
        select_numerator_and_denominator()
        self.insert_template("sqrt")
        assert self._latex() == r"\frac{\sqrt{ab}}{□}", self._latex()
        assert count_placeholders(self.root_slot) == 1

        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("b")
        select_numerator_and_denominator()
        self._on_delete()
        assert self._latex() == r"\frac{□}{□}", self._latex()
        assert count_placeholders(self.root_slot) == 2

        # 文本正前方（但不在格位最前方）按回格：删除的是左侧的相邻结构，
        # 绝不反过来删掉右侧的字符。这里用「求和 + 文本」构造同一行里的相邻结构。
        self.clear_formula()
        self.insert_template("sum")
        self._set_active(self.root_slot, len(self.root_slot.items) - 1, 0)
        self._insert_text("x")
        text_index = next(
            index
            for index, item in enumerate(self.root_slot.items)
            if isinstance(item, TextRun) and item.text == "x"
        )
        self._set_active(self.root_slot, text_index, 0)
        self._on_backspace()
        assert self._latex() == "x", self._latex()


    def _smoke_text_char_delete(self) -> None:
        # 文本内部按 Delete / 回格仍然只删一个字符；在文本末尾按 Delete 不跨到右侧。
        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("b")
        inside_fraction = self.root_slot.items[1]
        self._set_active(inside_fraction.denominator, 0, 1)
        self._on_delete()
        assert [type(item).__name__ for item in inside_fraction.denominator.items] == [
            "TextRun"
        ], "delete at the end of text must not cross to the right"
        self._set_active(inside_fraction.denominator, 0, 1)
        self._on_backspace()
        assert [
            type(item).__name__ for item in inside_fraction.denominator.items
        ] == ["Placeholder"]


    def _smoke_operator_char_delete(self) -> None:
        self.clear_formula()
        self.insert_template("sum")
        for value in ("1", "n", "x"):
            self._insert_text(value)
            self._move_selection(1)
        self._insert_text("+")
        self._set_active(self.root_slot, len(self.root_slot.items) - 1, 0)
        self._on_backspace()
        assert self._latex().endswith("x"), "operator char should be removed alone"


    def _smoke_drag_selection(self) -> None:
        # 拖动选择：从文本拖到算符上时连同结构一起选中，Backspace 一并删除；
        # 从空方框上开始拖动不能产生选择，也不能删除方框。
        self.clear_formula()
        self._insert_text("x")
        self.insert_template("sum")
        self._render()
        sum_box = next(box for box in self._node_boxes if isinstance(box.node, SumNode))
        text_hit = next(
            hit
            for hit in self._hit_areas
            if hit.kind == "text" and hit.slot is self.root_slot
        )
        start_x = int(text_hit.char_positions[0]) + 2
        start_y = int((text_hit.y1 + text_hit.y2) / 2)
        mid_y = int((sum_box.y1 + sum_box.y2) / 2)
        end_x = int(sum_box.x2) + 4
        self._on_canvas_drag_start(SimpleNamespace(x=start_x, y=start_y))
        self._on_canvas_drag_motion(SimpleNamespace(x=end_x, y=mid_y))
        self._on_canvas_drag_end(SimpleNamespace(x=end_x, y=mid_y))
        assert self._has_selection(), "dragging from text onto the structure should select it"
        selected_items = [
            type(segment.item).__name__ for segment in self._selection_state()[1]
        ]
        assert "SumNode" in selected_items, "the dragged-over structure should be selected"
        highlights = [
            self.canvas.coords(item)
            for item in self.canvas.find_all()
            if self.canvas.type(item) == "rectangle"
            and self.canvas.itemcget(item, "fill") == SELECTION_FILL
        ]
        expected_bounds = (sum_box.x1, sum_box.y1, sum_box.x2, sum_box.y2)
        assert any(
            all(
                abs(actual - expected) <= 1.0
                for actual, expected in zip(rect, expected_bounds)
            )
            for rect in highlights
        ), "selection highlight should match the structure bounds exactly"
        self._on_backspace()
        assert self._latex() == "", "deleting a selection should clear it"

        # 在分式分子（微分 dx^2/dx 的上方）里拖选：只要指针还留在这一行，
        # 焦点就不能跳到整个分式上，否则会把下面的 x 也一起选中。
        self.clear_formula()
        self.insert_template("derivative")
        self._insert_text("x^2")
        self._move_selection(1)
        self._insert_text("x")
        self._render()
        derivative = self.root_slot.items[1]
        numerator_text = derivative.numerator.items[1]
        numerator_hit = next(
            hit
            for hit in self._hit_areas
            if hit.kind == "text"
            and hit.slot is derivative.numerator
            and hit.index == 1
        )
        drag_y = int((numerator_hit.y1 + numerator_hit.y2) / 2)
        start_x = int(numerator_hit.char_positions[0]) + 2
        end_x = int(numerator_hit.char_positions[-1]) + 8
        self._on_canvas_drag_start(SimpleNamespace(x=start_x, y=drag_y))
        self._on_canvas_drag_motion(SimpleNamespace(x=end_x, y=drag_y))
        self._on_canvas_drag_end(SimpleNamespace(x=end_x, y=drag_y))
        selected_items = [segment.item for segment in self._selection_state()[1]]
        assert selected_items == [numerator_text], (
            "dragging inside one row must not select the other row of the fraction",
            [type(item).__name__ for item in selected_items],
        )
        self._collapse_selection()


    def _smoke_empty_box_and_highlights(self) -> None:
        # 空方框不是内容：在它上面拖动不产生选择；在格位最前方按回格时
        # 按「删除整个算符并用该格位内容替换」处理，空方框本身不会单独留下。
        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._render()
        empty_box = next(
            hit
            for hit in self._hit_areas
            if hit.kind == "placeholder"
            and hit.slot is self.root_slot.items[1].denominator
        )
        box_x = int((empty_box.x1 + empty_box.x2) / 2)
        box_y = int((empty_box.y1 + empty_box.y2) / 2)
        self._on_canvas_drag_start(SimpleNamespace(x=box_x, y=box_y))
        self._on_canvas_drag_motion(SimpleNamespace(x=box_x + 40, y=box_y))
        self._on_canvas_drag_end(SimpleNamespace(x=box_x + 40, y=box_y))
        assert not self._has_selection(), (
            "dragging on an empty box must not create a selection"
        )
        # 重新点空方框，再按回格：整个分式删除，用该格位（空）的内容替换。
        self._on_canvas_drag_start(SimpleNamespace(x=box_x, y=box_y))
        self._on_canvas_drag_end(SimpleNamespace(x=box_x, y=box_y))
        self._on_backspace()
        assert self._latex() == "", self._latex()

        # 选中整个结构时，结构内部的方框也要用选中底色，不能被方框颜色盖住。
        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._render()
        fraction_hit = next(
            hit
            for hit in self._hit_areas
            if hit.kind == "text" and hit.slot is self.root_slot.items[1].numerator
        )
        fraction_box = next(
            box for box in self._node_boxes if type(box.node).__name__ == "FractionNode"
        )
        mid_y = int((fraction_box.y1 + fraction_box.y2) / 2)
        self._on_canvas_drag_start(
            SimpleNamespace(
                x=int(fraction_hit.char_positions[0]) + 1,
                y=int((fraction_hit.y1 + fraction_hit.y2) / 2),
            )
        )
        self._on_canvas_drag_motion(SimpleNamespace(x=int(fraction_box.x2) + 30, y=mid_y))
        self._on_canvas_drag_end(SimpleNamespace(x=int(fraction_box.x2) + 30, y=mid_y))
        assert self._has_selection(), "dragging from text should select the fraction"
        box_fills = [
            self.canvas.itemcget(item, "fill")
            for item in self.canvas.find_all()
            if self.canvas.type(item) == "rectangle"
        ]
        assert box_fills.count(SELECTION_FILL) >= 2, (
            "selected structure boxes should use the selection color"
        )
        self._on_canvas_drag_end(SimpleNamespace(x=5, y=5))
        self._collapse_selection()


    def _smoke_selection_into_main_box(self) -> None:
        """选中内容后插入带方框的结构：替换选中内容，选中内容进「主要方框」。"""

        def select(segments, anchor, focus):
            """直接把拖选状态设成指定片段区间，省去逐像素模拟拖动。"""
            self._collapse_selection()
            self._selection_segments = list(segments)
            self._selection_anchor = anchor
            self._selection_focus = focus

        # 求和 → 根式：整个求和进被开方数（根号里面）。
        self.clear_formula()
        self.insert_template("sum")
        for value in ("i=1", "n", "i^2"):
            self._insert_text(value)
            self._move_selection(1)
        self._render()
        segments = self._collect_segments()
        sum_segment = next(s for s in segments if isinstance(s.item, SumNode))
        position = segments.index(sum_segment)
        select(segments, (position, 0), (position, 0))
        self.insert_template("sqrt")
        assert self._latex() == r"\sqrt{\sum_{i=1}^{n} i^2}", self._latex()

        # 文本 → 积分：文本进被积函数，上下限仍然是空方框。
        self.clear_formula()
        self._insert_text("x+1")
        self._render()
        segments = self._collect_segments()
        select(segments, (0, 0), (0, 3))
        self.insert_template("integral")
        assert self._latex() == r"\int_{□}^{□} x+1\,\mathrm{d}□", self._latex()

        # 文本中段 → 分式：只移动选中的字符，没选中的部分留在原处。
        self.clear_formula()
        self._insert_text("abc")
        self._render()
        segments = self._collect_segments()
        select(segments, (0, 1), (0, 2))
        self.insert_template("fraction")
        assert self._latex() == r"a\frac{b}{□}c", self._latex()

        # 文本 → 顶标：进顶标内容；结构里没有空方框时，光标落在它右侧。
        self.clear_formula()
        self._insert_text("v")
        self._render()
        segments = self._collect_segments()
        select(segments, (0, 0), (0, 1))
        self.insert_template("hat")
        assert self._latex() == r"\hat{v}", self._latex()
        assert isinstance(self._active_item(), Placeholder), (
            "with all boxes filled the caret should sit in the position right of the structure"
        )

        # n 次根：进被开方数（根号里面），不是根指数。
        self.clear_formula()
        self._insert_text("y")
        self._render()
        segments = self._collect_segments()
        select(segments, (0, 0), (0, 1))
        self.insert_template("nth_root")
        assert self._latex() == r"\sqrt[□]{y}", self._latex()

        # 同时选中结构和它内部的文字：内容只移动一次，不重复。
        self.clear_formula()
        self.insert_template("fraction")
        self._insert_text("a")
        self._move_selection(1)
        self._insert_text("b")
        self._render()
        segments = self._collect_segments()
        fraction_segment = next(s for s in segments if isinstance(s.item, FractionNode))
        inner_segment = next(
            s for s in segments if isinstance(s.item, TextRun) and s.item.text == "a"
        )
        select(
            segments,
            (segments.index(fraction_segment), 0),
            (segments.index(inner_segment), 1),
        )
        self.insert_template("integral")
        assert self._latex() == r"\int_{□}^{□} \frac{a}{b}\,\mathrm{d}□", self._latex()

        # 矩阵 → 平方根：进第一个单元格。
        self.clear_formula()
        self.insert_matrix(2, 2)
        for value in ("1", "2", "3", "4"):
            self._insert_text(value)
            self._move_selection(1)
        self._render()
        segments = self._collect_segments()
        matrix_segment = next(s for s in segments if isinstance(s.item, MatrixNode))
        position = segments.index(matrix_segment)
        select(segments, (position, 0), (position, 0))
        self.insert_template("sqrt")
        assert self._latex() == (
            r"\sqrt{\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}}"
        ), self._latex()


    # -- 源码框双向编辑 -------------------------------------------------------

    def _smoke_source_edit(self) -> None:
        """源码 → 画布 → 源码：往返不变量、失焦应用、错误保留、Esc 放弃。"""
        for label, node in self._canonical_source_cases():
            source = node if isinstance(node, str) else (
                serialize_slot(node) if isinstance(node, Slot) else serialize_item(node)
            )
            parsed = parse_source(source)
            normalize_free_boundaries(parsed)
            assert serialize_slot(parsed) == source, (label, source, serialize_slot(parsed))

        # 未填完的公式也显示「含方框的完整源码」，但复制按钮不可用。
        self.clear_formula()
        self.insert_template("fraction")
        self._render()
        source = self.output.get("1.0", "end-1c")
        assert source == "$$\n\\frac{□}{□}\n$$", source
        assert self.copy_button.instate(["disabled"])

        # 改源码 → 应用 → 画布、源码、复制按钮一起更新。
        self._type_source("$$\n\\sum_{i=1}^{n} {i}^{2}\n$$\n")
        assert self._source_dirty, "typing in the source box should mark it dirty"
        assert self._apply_source_edit()
        assert any(isinstance(item, SumNode) for item in self.root_slot.items), self.root_slot.items
        assert self._latex() == r"\sum_{i=1}^{n} {i}^{2}", self._latex()
        self._render()
        assert self.canvas.find_all(), "canvas should be re-rendered from the source"
        assert self.output.get("1.0", "end-1c") == "$$\n\\sum_{i=1}^{n} {i}^{2}\n$$"
        assert self.copy_button.instate(["!disabled"])
        assert not self._source_dirty

        # 宽容写法会被规范化，但不会报错。
        self._type_source(r"$$\int_0^1 x^2\,\mathrm{d}x$$")
        assert self._apply_source_edit()
        assert self._latex() == r"\int_{0}^{1} {x}^{2}\,\mathrm{d}x", self._latex()
        assert self.output.get("1.0", "end-1c") == (
            "$$\n\\int_{0}^{1} {x}^{2}\\,\\mathrm{d}x\n$$"
        ), self.output.get("1.0", "end-1c")

        # 点源码框内部不应用；点画布等其它区域才应用。
        self._type_source("$$a+b$$")
        self._on_any_click(SimpleNamespace(widget=self.output))
        assert self._source_dirty, "clicking inside the source box must not apply the edit"
        self._on_any_click(SimpleNamespace(widget=self.canvas))
        assert not self._source_dirty
        assert self._latex() == "a+b", self._latex()

        # Ctrl+Enter 立即应用。
        self._type_source("$$c-d$$")
        assert self._on_source_apply() == "break"
        assert self._latex() == "c-d", self._latex()

        # 不支持的语法：画布保持不变，用户输入保留在框里等修正。
        before = self._latex()
        self._type_source(r"$$\left( x \right)$$")
        assert not self._apply_source_edit()
        assert self._latex() == before, "canvas must not change on a parse error"
        assert self._source_dirty
        assert self.output.get("1.0", "end-1c") == r"$$\left( x \right)$$"

        # Esc 放弃修改，恢复成画布当前公式的源码。
        self._on_source_revert()
        assert not self._source_dirty
        assert self.output.get("1.0", "end-1c") == "$$\n" + before + "\n$$"

        # 源码驱动的改动可以撤销（撤销后回到上一条公式）。
        self._type_source("$$x+1$$")
        assert self._apply_source_edit()
        assert self._latex() == "x+1", self._latex()
        self.undo()
        assert self._latex() == before, self._latex()

        # 结构化源码还能在画布上继续编辑（解析出的方框可填）。
        self._type_source(r"$$\frac{□}{□}$$")
        assert self._apply_source_edit()
        assert count_placeholders(self.root_slot) == 2
        assert isinstance(self.active_slot, Slot)
        self._insert_text("1")
        assert self._latex().startswith(r"\frac{1}"), self._latex()


    def _canonical_source_cases(self):
        """编辑器自己的规范输出：解析回来必须一模一样。"""

        def fill(slot, text):
            slot.items = [TextRun(text)]

        cases = []

        def add(label, node, *values):
            for slot, value in zip(self._slots_of(node), values):
                fill(slot, value)
            cases.append((label, node))

        sum_node = make_template("sum")
        add("sum", sum_node, "i=1", "n", "i·x")

        integral = make_template("integral")
        add("integral", integral, "0", "1", "x+1", "x")

        derivative = make_template("derivative")
        add("derivative", derivative, "y", "x")

        fraction = make_template("fraction")
        add("fraction", fraction, "√2", "2")

        power = make_template("power")
        add("power", power, "x+1", "2")

        subscript = make_template("subscript")
        add("subscript", subscript, "a", "ij")

        subsup = make_template("sub_sup")
        add("sub_sup", subsup, "a", "i", "2")

        for key in ACCENT_LATEX:
            accent = make_template(key)
            add("accent:" + key, accent, "AB")

        root = make_template("sqrt")
        add("sqrt", root, "x+y")

        nth = make_template("nth_root")
        add("nth_root", nth, "x", "3")

        matrix = make_matrix_node(2, 2)
        for cell, value in zip(self._slots_of(matrix), ("a", "b", "c", "d")):
            fill(cell, value)
        cases.append(("matrix", matrix))

        vector = make_matrix_node(3, 1)
        for cell, value in zip(self._slots_of(vector), ("1", "2", "3")):
            fill(cell, value)
        cases.append(("vector", vector))

        # 未填完的结构（含 □ 的规范输出）
        for key in ("sum", "integral", "fraction", "sqrt"):
            cases.append(("empty:" + key, make_template(key)))

        # 嵌套
        nested = make_template("sum")
        fill(nested.lower, "i=1")
        fill(nested.upper, "n")
        inner = make_template("power")
        fill(inner.base, "i")
        fill(inner.exponent, "2")
        nested.body.items = [inner]
        cases.append(("nested", nested))

        text = Slot([TextRun("a·b×c≤d + 1′")], role="公式", row=True)
        cases.append(("symbols", text))
        return cases


    def _slots_of(self, node):
        """按阅读顺序给出结构内部的格位（顺序固定，方便批量填内容）。"""
        from .model import child_slots

        return list(child_slots(node))


    def _type_source(self, text: str) -> None:
        """模拟用户在源码框里打字（走 <<Modified>> 的脏标记流程）。"""
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.root.update()
        self._collapse_selection()
