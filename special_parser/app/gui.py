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


class ParserWindow:
    """Desktop window for selecting inputs and viewing deterministic results."""

    def __init__(self, root: tk.Tk) -> None:
        """Create widgets and initialize input-path state."""
        self.root = root
        self.root.title("特殊格式文件解析器")
        self.root.geometry("940x680")
        self.root.minsize(720, 480)
        self.sample_path = tk.StringVar()
        self.spec_path = tk.StringVar()
        self.contract_path = tk.StringVar()
        self._set_icon()
        self._build_widgets()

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
        container.rowconfigure(4, weight=1)

        self._add_file_row(container, 0, "样本文件", self.sample_path, self._choose_sample)
        self._add_file_row(container, 1, "ParserSpec JSON", self.spec_path, self._choose_spec)
        self._add_file_row(container, 2, "功能契约（可选）", self.contract_path, self._choose_contract)

        actions = ttk.Frame(container)
        actions.grid(row=3, column=0, columnspan=3, sticky="w", pady=(12, 10))
        ttk.Button(actions, text="开始解析", command=self._analyze).pack(side=tk.LEFT)
        ttk.Button(actions, text="清空结果", command=self._clear).pack(side=tk.LEFT, padx=(8, 0))

        self.output = tk.Text(container, wrap=tk.NONE, height=20, state=tk.DISABLED)
        self.output.grid(row=4, column=0, columnspan=3, sticky="nsew")
        scroll = ttk.Scrollbar(container, orient=tk.VERTICAL, command=self.output.yview)
        scroll.grid(row=4, column=3, sticky="ns")
        self.output.configure(yscrollcommand=scroll.set)

    def _add_file_row(self, parent: ttk.Frame, row: int, label: str, variable: tk.StringVar,
                      command: Callable[[], None]) -> None:
        """Add a labeled path entry with a browse button."""
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=4)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=4)
        ttk.Button(parent, text="浏览…", command=command).grid(row=row, column=2, padx=(8, 0), pady=4)

    def _choose_sample(self) -> None:
        """Choose a sample file."""
        path = filedialog.askopenfilename(title="选择要解析的样本文件")
        if path:
            self.sample_path.set(path)

    def _choose_spec(self) -> None:
        """Choose a JSON ParserSpec."""
        path = filedialog.askopenfilename(
            title="选择 ParserSpec 文件",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")])
        if path:
            self.spec_path.set(path)

    def _choose_contract(self) -> None:
        """Choose an optional text contract."""
        path = filedialog.askopenfilename(
            title="选择功能契约",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if path:
            self.contract_path.set(path)

    def _analyze(self) -> None:
        """Load selected files, run the parser, and display a JSON report."""
        sample = self.sample_path.get().strip()
        spec_file = self.spec_path.get().strip()
        if not sample or not spec_file:
            messagebox.showwarning("缺少输入", "请选择样本文件和 ParserSpec JSON。")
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
                messagebox.showwarning("分析未通过", "解析或功能契约验证未通过；请查看结果详情。")
        except (OSError, UnicodeError, json.JSONDecodeError, SpecError, ParserError, ContractError) as error:
            detail = {"code": getattr(error, "code", "INPUT_ERROR"),
                      "message": str(error),
                      "context": getattr(error, "context", {})}
            self._display({"ok": False, "error": detail})
            messagebox.showerror("分析失败", f"[{detail['code']}] {detail['message']}")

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
