#!/usr/bin/env pythonw
"""
service_check_gui.pyw — Double-clickable GUI for service checks (HTTP/TCP/DNS).
- Prompts you to choose a JSON config (via file dialog).
- Runs checks in parallel and shows results in a table with ✅/❌, time, and detail.
- Buttons: Open Config, Re-run, Save JSON, Quit.
- Pure stdlib: tkinter + urllib + socket + threads. No pip deps.
"""

from __future__ import annotations
import json, socket, time, urllib.request, concurrent.futures as cf, sys, os
from dataclasses import dataclass, asdict
from typing import Optional, List, Dict
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ----------------- Data models -----------------
@dataclass
class Check:
    name: str
    type: str  # "http" | "tcp" | "dns"
    url: Optional[str] = None
    expect_status: int = 200
    contains: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = None
    timeout: float = 3.0

@dataclass
class CheckResult:
    name: str
    type: str
    ok: bool
    elapsed_ms: int
    detail: str

# ----------------- Runners -----------------
def run_http(ch: Check) -> CheckResult:
    assert ch.url, "HTTP check requires 'url'"
    start = time.time()
    try:
        req = urllib.request.Request(ch.url, method="GET")
        with urllib.request.urlopen(req, timeout=ch.timeout) as resp:
            status = resp.getcode()
            body = resp.read()
        elapsed = int((time.time() - start) * 1000)
        if status != ch.expect_status:
            return CheckResult(ch.name, "http", False, elapsed, f"Status {status} != {ch.expect_status}")
        if ch.contains is not None and ch.contains.encode() not in body:
            return CheckResult(ch.name, "http", False, elapsed, f"Body missing '{ch.contains}'")
        return CheckResult(ch.name, "http", True, elapsed, f"HTTP {status}")
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        return CheckResult(ch.name, "http", False, elapsed, f"{type(e).__name__}: {e}")

def run_tcp(ch: Check) -> CheckResult:
    assert ch.host and ch.port, "TCP check requires 'host' and 'port'"
    start = time.time()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(ch.timeout)
    try:
        s.connect((ch.host, int(ch.port)))
        elapsed = int((time.time() - start) * 1000)
        return CheckResult(ch.name, "tcp", True, elapsed, f"Connected to {ch.host}:{ch.port}")
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        return CheckResult(ch.name, "tcp", False, elapsed, f"{type(e).__name__}: {e}")
    finally:
        try: s.close()
        except Exception: pass

def run_dns(ch: Check) -> CheckResult:
    assert ch.host, "DNS check requires 'host'"
    start = time.time()
    try:
        ip = socket.gethostbyname(ch.host)
        elapsed = int((time.time() - start) * 1000)
        return CheckResult(ch.name, "dns", True, elapsed, f"{ch.host} -> {ip}")
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        return CheckResult(ch.name, "dns", False, elapsed, f"{type(e).__name__}: {e}")

RUNNERS = {"http": run_http, "tcp": run_tcp, "dns": run_dns}

# ----------------- Orchestration -----------------
def load_checks(path: str) -> List[Check]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("checks", data)
    return [Check(**item) for item in items]

def run_checks(checks: List[Check], max_workers: int = 16) -> List[CheckResult]:
    results: List[CheckResult] = []
    with cf.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(RUNNERS.get(ch.type, _unsupported), ch) for ch in checks]
        for fut in cf.as_completed(futs):
            results.append(fut.result())
    # preserve input order
    by_name = {r.name: r for r in results}
    return [by_name[c.name] for c in checks]

def _unsupported(ch: Check) -> CheckResult:
    return CheckResult(ch.name, ch.type, False, 0, f"Unsupported type '{ch.type}'")

# ----------------- GUI -----------------
EXAMPLE = {
    "checks": [
        {"name": "Homepage", "type": "http", "url": "https://httpbin.org/get", "expect_status": 200, "timeout": 3.0},
        {"name": "API 200", "type": "http", "url": "https://httpbin.org/status/200", "expect_status": 200, "timeout": 3.0},
        {"name": "DNS google.com", "type": "dns", "host": "google.com", "timeout": 2.0},
        {"name": "Local Redis", "type": "tcp", "host": "127.0.0.1", "port": 6379, "timeout": 1.0},
    ]
}

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Service Dependency Checker")
        self.geometry("980x520")
        self.minsize(760, 420)
        self.config_path: Optional[str] = None
        self.results: List[CheckResult] = []

        # Top bar
        top = ttk.Frame(self, padding=8)
        top.pack(side=tk.TOP, fill=tk.X)
        self.path_var = tk.StringVar(value="No config loaded")
        ttk.Button(top, text="Open Config…", command=self.on_open).pack(side=tk.LEFT)
        ttk.Button(top, text="Re-run", command=self.on_run, state=tk.DISABLED).pack(side=tk.LEFT, padx=(8,0))
        ttk.Button(top, text="Save JSON…", command=self.on_save, state=tk.DISABLED).pack(side=tk.LEFT, padx=(8,0))
        ttk.Button(top, text="Example JSON…", command=self.on_example).pack(side=tk.LEFT, padx=(8,0))
        ttk.Label(top, textvariable=self.path_var).pack(side=tk.RIGHT)

        # Table
        cols = ("name","type","ok","elapsed","detail")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=18)
        for cid, text, width in [
            ("name","Name",180), ("type","Type",60), ("ok","OK",50), ("elapsed","Elapsed",80), ("detail","Detail",580)
        ]:
            self.tree.heading(cid, text=text)
            self.tree.column(cid, width=width, anchor=tk.W)
        self.tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=8)

        # Status bar
        self.status = tk.StringVar(value="Ready")
        ttk.Label(self, textvariable=self.status, anchor=tk.W).pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0,8))

        # Prompt immediately on double-click launch
        self.after(200, self.on_open)

    def on_open(self):
        path = filedialog.askopenfilename(
            title="Open checks.json",
            filetypes=[("JSON files","*.json"), ("All files","*.*")]
        )
        if not path:
            self.status.set("No file chosen.")
            return
        self.config_path = path
        self.path_var.set(os.path.basename(path))
        self.status.set("Loading config…")
        try:
            self.checks = load_checks(path)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load config:\n{e}")
            self.status.set("Failed to load config.")
            return
        self.status.set(f"Loaded {len(self.checks)} checks. Running…")
        self.disable_buttons()
        self.after(50, self._run_async)

    def on_run(self):
        if not getattr(self, "checks", None):
            return
        self.status.set("Running checks…")
        self.disable_buttons()
        self.after(50, self._run_async)

    def _run_async(self):
        # run in a thread pool to keep UI responsive
        with cf.ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(run_checks, self.checks, 16)
            try:
                self.results = fut.result()
            except Exception as e:
                messagebox.showerror("Error", f"Failed to run checks:\n{e}")
                self.status.set("Run failed.")
                self.enable_buttons()
                return
        self._populate_table()
        passed = sum(1 for r in self.results if r.ok)
        total = len(self.results)
        self.status.set(f"Done. {passed}/{total} passed, {total - passed} failed.")
        self.enable_buttons()

    def _populate_table(self):
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for r in self.results:
            ok = "✅" if r.ok else "❌"
            self.tree.insert("", tk.END, values=(r.name, r.type, ok, f"{r.elapsed_ms} ms", r.detail))

    def on_save(self):
        if not self.results:
            return
        payload = {
            "summary": {
                "total": len(self.results),
                "passed": sum(1 for r in self.results if r.ok),
                "failed": sum(1 for r in self.results if not r.ok),
            },
            "results": [asdict(r) for r in self.results],
        }
        path = filedialog.asksaveasfilename(
            title="Save results as JSON",
            defaultextension=".json",
            filetypes=[("JSON files","*.json")]
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            self.status.set(f"Saved results to {os.path.basename(path)}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save file:\n{e}")

    def on_example(self):
        path = filedialog.asksaveasfilename(
            title="Save example checks.json",
            initialfile="checks.json",
            defaultextension=".json",
            filetypes=[("JSON files","*.json")]
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(EXAMPLE, f, indent=2)
            self.status.set(f"Example saved: {os.path.basename(path)}")
            messagebox.showinfo("Example saved", f"Example config written to:\n{path}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to write example:\n{e}")

    def disable_buttons(self):
        for child in self.winfo_children():
            if isinstance(child, ttk.Frame):
                for btn in child.winfo_children():
                    if isinstance(btn, ttk.Button) and btn.cget("text") in {"Re-run","Save JSON…"}:
                        btn.state(["disabled"])

    def enable_buttons(self):
        for child in self.winfo_children():
            if isinstance(child, ttk.Frame):
                for btn in child.winfo_children():
                    if isinstance(btn, ttk.Button) and btn.cget("text") in {"Re-run","Save JSON…"}:
                        btn.state(["!disabled"])

if __name__ == "__main__":
    try:
        App().mainloop()
    except Exception as e:
        # If run via python.exe (console visible), at least show the error
        messagebox.showerror("Fatal error", str(e))
        raise
