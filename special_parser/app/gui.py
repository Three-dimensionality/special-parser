"""Tkinter desktop front end for local ParserSpec analysis."""

from __future__ import annotations

import json
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from special_parser.combinators.base import ParserError
from special_parser.spec.contract import ContractError, evaluate_contract, parse_contract
from special_parser.spec.parser_spec import ParserSpec, SpecError
from special_parser.verify.executor import execute


_TEXT = {
    "zh": {
        "title": "特殊格式文件解析器",
        "language": "语言 / Language",
        "sample": "样本文件",
        "spec": "ParserSpec JSON",
        "contract": "功能契约（可选）",
        "browse": "浏览…",
        "analyze": "开始解析",
        "clear": "清空结果",
        "choose_sample": "选择要解析的样本文件",
        "choose_spec": "选择 ParserSpec 文件",
        "choose_contract": "选择功能契约",
        "json_file": "JSON 文件",
        "text_file": "文本文件",
        "all_files": "所有文件",
        "missing_title": "缺少输入",
        "missing_message": "请选择样本文件和 ParserSpec JSON。",
        "failed_title": "分析未通过",
        "failed_message": "解析或功能契约验证未通过；请查看结果详情。",
        "error_title": "分析失败",
    },
    "en": {
        "title": "Special Parser",
        "language": "Language",
        "sample": "Sample file",
        "spec": "ParserSpec JSON",
        "contract": "Function contract (optional)",
        "browse": "Browse...",
        "analyze": "Analyze",
        "clear": "Clear results",
        "choose_sample": "Choose a sample file",
        "choose_spec": "Choose a ParserSpec file",
        "choose_contract": "Choose a function contract",
        "json_file": "JSON files",
        "text_file": "Text files",
        "all_files": "All files",
        "missing_title": "Missing input",
        "missing_message": "Select both a sample file and a ParserSpec JSON file.",
        "failed_title": "Validation failed",
        "failed_message": "Parsing or contract validation failed. See the report for details.",
        "error_title": "Analysis failed",
    },
}


class ParserWindow:
    """Desktop window for selecting inputs and viewing deterministic results."""

    def __init__(self, root: tk.Tk) -> None:
        """Create widgets and initialize input-path state."""
        self.root = root
        self.root.geometry("940x680")
        self.root.minsize(720, 480)
        self.language = tk.StringVar(value="简体中文")
        self.sample_path = tk.StringVar()
        self.spec_path = tk.StringVar()
        self.contract_path = tk.StringVar()
        self._localized: list[tuple[Any, str]] = []
        self._set_icon()
        self._build_widgets()
        self._apply_language()

    def _set_icon(self) -> None:
        """Apply the project icon in both source and PyInstaller execution."""
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
        icon_path = base / "assets" / "icon.ico"
        if not icon_path.exists():
            icon_path = Path(__file__).resolve().parents[2] / "icon.ico"
        if icon_path.is_file():
            self.root.iconbitmap(str(icon_path))

    def _build_widgets(self) -> None:
        """Create file selectors, action button, and output area."""
        container = ttk.Frame(self.root, padding=16)
        container.pack(fill=tk.BOTH, expand=True)
        container.columnconfigure(1, weight=1)
        container.rowconfigure(5, weight=1)

        language_label = ttk.Label(container)
        language_label.grid(row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 8))
        self._localized.append((language_label, "language"))
        language_select = ttk.Combobox(container, textvariable=self.language,
                                       values=("简体中文", "English"), state="readonly", width=12)
        language_select.grid(row=0, column=1, sticky="w", pady=(0, 8))
        language_select.bind("<<ComboboxSelected>>", self._language_changed)

        self._add_file_row(container, 1, "sample", self.sample_path, self._choose_sample)
        self._add_file_row(container, 2, "spec", self.spec_path, self._choose_spec)
        self._add_file_row(container, 3, "contract", self.contract_path, self._choose_contract)

        actions = ttk.Frame(container)
        actions.grid(row=4, column=0, columnspan=3, sticky="w", pady=(12, 10))
        analyze_button = ttk.Button(actions, command=self._analyze)
        analyze_button.pack(side=tk.LEFT)
        self._localized.append((analyze_button, "analyze"))
        clear_button = ttk.Button(actions, command=self._clear)
        clear_button.pack(side=tk.LEFT, padx=(8, 0))
        self._localized.append((clear_button, "clear"))

        self.output = tk.Text(container, wrap=tk.NONE, height=20, state=tk.DISABLED)
        self.output.grid(row=5, column=0, columnspan=3, sticky="nsew")
        scroll = ttk.Scrollbar(container, orient=tk.VERTICAL, command=self.output.yview)
        scroll.grid(row=5, column=3, sticky="ns")
        self.output.configure(yscrollcommand=scroll.set)

    def _add_file_row(self, parent: ttk.Frame, row: int, label_key: str, variable: tk.StringVar,
                      command: Callable[[], None]) -> None:
        """Add a labeled path entry with a browse button."""
        label = ttk.Label(parent)
        label.grid(row=row, column=0, sticky="w", padx=(0, 10), pady=4)
        self._localized.append((label, label_key))
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=4)
        browse_button = ttk.Button(parent, command=command)
        browse_button.grid(row=row, column=2, padx=(8, 0), pady=4)
        self._localized.append((browse_button, "browse"))

    def _language_changed(self, event: tk.Event[tk.Misc] | None = None) -> None:
        """Apply the newly selected interface language."""
        self._apply_language()

    def _apply_language(self) -> None:
        """Update window and all visible controls in the selected language."""
        language = {"简体中文": "zh", "English": "en"}.get(self.language.get(), "zh")
        if language not in _TEXT:
            language = "zh"
            self.language.set("简体中文")
        labels = _TEXT[language]
        self.root.title(labels["title"])
        for widget, key in self._localized:
            widget.configure(text=labels[key])

    def _choose_sample(self) -> None:
        """Choose a sample file."""
        labels = _TEXT[{"简体中文": "zh", "English": "en"}.get(self.language.get(), "zh")]
        path = filedialog.askopenfilename(title=labels["choose_sample"])
        if path:
            self.sample_path.set(path)

    def _choose_spec(self) -> None:
        """Choose a JSON ParserSpec."""
        labels = _TEXT[{"简体中文": "zh", "English": "en"}.get(self.language.get(), "zh")]
        path = filedialog.askopenfilename(
            title=labels["choose_spec"],
            filetypes=[(labels["json_file"], "*.json"), (labels["all_files"], "*.*")])
        if path:
            self.spec_path.set(path)

    def _choose_contract(self) -> None:
        """Choose an optional text contract."""
        labels = _TEXT[{"简体中文": "zh", "English": "en"}.get(self.language.get(), "zh")]
        path = filedialog.askopenfilename(
            title=labels["choose_contract"],
            filetypes=[(labels["text_file"], "*.txt"), (labels["all_files"], "*.*")])
        if path:
            self.contract_path.set(path)

    def _analyze(self) -> None:
        """Load selected files, run the parser, and display a JSON report."""
        sample = self.sample_path.get().strip()
        spec_file = self.spec_path.get().strip()
        labels = _TEXT[{"简体中文": "zh", "English": "en"}.get(self.language.get(), "zh")]
        if not sample or not spec_file:
            messagebox.showwarning(labels["missing_title"], labels["missing_message"])
            return
        try:
            data = Path(sample).read_bytes()
            spec_value = json.loads(Path(spec_file).read_text(encoding="utf-8"))
            spec = ParserSpec.from_dict(spec_value)
            report = execute(data, spec, require_eof=False)
            if self.contract_path.get().strip():
                raw_contract = Path(self.contract_path.get().strip()).read_text(encoding="utf-8")
                contract = parse_contract(raw_contract)
                report["contract"] = evaluate_contract(contract, report, data=data, spec=spec)
                report["ok"] = report["ok"] and report["contract"]["ok"]
            self._display(report)
            if not report["ok"]:
                messagebox.showwarning(labels["failed_title"], labels["failed_message"])
        except (OSError, UnicodeError, json.JSONDecodeError, SpecError, ParserError, ContractError) as error:
            detail = {"code": getattr(error, "code", "INPUT_ERROR"),
                      "message": str(error),
                      "context": getattr(error, "context", {})}
            self._display({"ok": False, "error": detail})
            messagebox.showerror(labels["error_title"], f"[{detail['code']}] {detail['message']}")

    def _display(self, report: dict[str, Any]) -> None:
        """Replace the output view with a JSON-formatted report."""
        self.output.configure(state=tk.NORMAL)
        self.output.delete("1.0", tk.END)
        self.output.insert("1.0", json.dumps(report, ensure_ascii=False, indent=2, default=_json_default))
        self.output.configure(state=tk.DISABLED)

    def _clear(self) -> None:
        """Clear the output view."""
        self.output.configure(state=tk.NORMAL)
        self.output.delete("1.0", tk.END)
        self.output.configure(state=tk.DISABLED)


def _json_default(value: Any) -> Any:
    """Convert bytes to a compact JSON representation."""
    if isinstance(value, bytes):
        return {"hex": value.hex(), "length": len(value)}
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def main() -> int:
    """Start the desktop application."""
    root = tk.Tk()
    ParserWindow(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
