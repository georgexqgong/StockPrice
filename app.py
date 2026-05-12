import json
import os
import threading
from datetime import datetime, time
from zoneinfo import ZoneInfo
import tkinter as tk
from tkinter import ttk, messagebox
import urllib.request
import urllib.parse

APP_TITLE = "桌面自选助手"
DATA_FILE = "watchlist.json"
SYNC_INTERVAL_MS = 30 * 60 * 1000
TRADING_TZ = ZoneInfo("America/New_York")
TRADING_START = time(9, 30)
TRADING_END = time(15, 0)


class DesktopQuoteApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("860x520")

        self.symbols = []
        self.sync_in_progress = False

        self._build_ui()
        self._load_symbols()
        self._refresh_symbols_view()
        self._schedule_periodic_sync()

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(main)
        left.pack(side=tk.LEFT, fill=tk.Y)

        right = ttk.Frame(main)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0))

        ttk.Label(left, text="自选代码", font=("Arial", 11, "bold")).pack(anchor="w")

        self.symbol_list = tk.Listbox(left, width=20, height=20)
        self.symbol_list.pack(fill=tk.Y, pady=(8, 8))

        entry_bar = ttk.Frame(left)
        entry_bar.pack(fill=tk.X)

        self.new_symbol_var = tk.StringVar()
        self.entry_symbol = ttk.Entry(entry_bar, textvariable=self.new_symbol_var, width=16)
        self.entry_symbol.pack(side=tk.LEFT)
        self.entry_symbol.bind("<Return>", lambda _e: self.add_symbol())

        ttk.Button(entry_bar, text="添加", command=self.add_symbol).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(left, text="移除选中", command=self.remove_selected).pack(fill=tk.X, pady=(8, 0))

        toolbar = ttk.Frame(right)
        toolbar.pack(fill=tk.X)

        ttk.Button(toolbar, text="立即同步", command=self.manual_sync).pack(side=tk.LEFT)
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(toolbar, textvariable=self.status_var).pack(side=tk.LEFT, padx=(12, 0))

        columns = ("symbol", "name", "price", "change", "percent", "updated")
        self.table = ttk.Treeview(right, columns=columns, show="headings", height=20)
        for key, text, width in [
            ("symbol", "代码", 90),
            ("name", "名称", 200),
            ("price", "最新", 100),
            ("change", "涨跌", 90),
            ("percent", "幅度", 90),
            ("updated", "更新时间", 180),
        ]:
            self.table.heading(key, text=text)
            self.table.column(key, width=width, anchor=tk.CENTER)

        self.table.pack(fill=tk.BOTH, expand=True, pady=(10, 0))

        hint = "自动更新时段：工作日 9:30-15:00（美东时间），每 30 分钟一次"
        ttk.Label(right, text=hint, foreground="#666").pack(anchor="w", pady=(8, 0))

    def add_symbol(self):
        symbol = self.new_symbol_var.get().strip().upper()
        if not symbol:
            return
        if symbol in self.symbols:
            messagebox.showinfo(APP_TITLE, "该代码已存在")
            return
        self.symbols.append(symbol)
        self.symbols.sort()
        self.new_symbol_var.set("")
        self._save_symbols()
        self._refresh_symbols_view()

    def remove_selected(self):
        selection = self.symbol_list.curselection()
        if not selection:
            return
        idx = selection[0]
        symbol = self.symbol_list.get(idx)
        if symbol in self.symbols:
            self.symbols.remove(symbol)
        self._save_symbols()
        self._refresh_symbols_view()
        for item in self.table.get_children():
            if self.table.item(item, "values")[0] == symbol:
                self.table.delete(item)

    def _refresh_symbols_view(self):
        self.symbol_list.delete(0, tk.END)
        for s in self.symbols:
            self.symbol_list.insert(tk.END, s)

    def _load_symbols(self):
        if not os.path.exists(DATA_FILE):
            self.symbols = ["AAPL", "MSFT", "TSLA"]
            self._save_symbols()
            return
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.symbols = sorted({s.strip().upper() for s in data.get("symbols", []) if s.strip()})
        except Exception:
            self.symbols = ["AAPL", "MSFT", "TSLA"]

    def _save_symbols(self):
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump({"symbols": self.symbols}, f, ensure_ascii=False, indent=2)

    def manual_sync(self):
        self._start_sync(force=True)

    def _schedule_periodic_sync(self):
        self._start_sync(force=False)
        self.root.after(SYNC_INTERVAL_MS, self._schedule_periodic_sync)

    def _is_trading_window(self):
        now = datetime.now(TRADING_TZ)
        return now.weekday() < 5 and TRADING_START <= now.time() <= TRADING_END

    def _start_sync(self, force=False):
        if self.sync_in_progress:
            return
        if not force and not self._is_trading_window():
            self.status_var.set("未在自动更新时段")
            return
        if not self.symbols:
            self.status_var.set("请先添加代码")
            return

        self.sync_in_progress = True
        self.status_var.set("同步中...")
        threading.Thread(target=self._sync_worker, daemon=True).start()

    def _sync_worker(self):
        try:
            payload = self._fetch_quotes(self.symbols)
            self.root.after(0, lambda: self._render_quotes(payload))
            self.root.after(0, lambda: self.status_var.set("同步完成"))
        except Exception as e:
            self.root.after(0, lambda: self.status_var.set(f"同步失败: {e}"))
        finally:
            self.sync_in_progress = False

    def _fetch_quotes(self, symbols):
        joined = ",".join(symbols)
        query = urllib.parse.urlencode({"symbols": joined})
        url = f"https://query1.finance.yahoo.com/v7/finance/quote?{query}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        result = {}
        for item in data.get("quoteResponse", {}).get("result", []):
            symbol = item.get("symbol", "")
            result[symbol] = {
                "symbol": symbol,
                "name": item.get("shortName", "-"),
                "price": item.get("regularMarketPrice", "-"),
                "change": item.get("regularMarketChange", "-"),
                "percent": item.get("regularMarketChangePercent", "-"),
                "updated": datetime.fromtimestamp(item.get("regularMarketTime", 0), TRADING_TZ).strftime("%Y-%m-%d %H:%M:%S") if item.get("regularMarketTime") else "-",
            }
        return result

    def _render_quotes(self, quotes):
        for s in self.symbols:
            q = quotes.get(s, {"symbol": s, "name": "-", "price": "-", "change": "-", "percent": "-", "updated": "-"})
            values = (
                q["symbol"],
                q["name"],
                q["price"],
                q["change"],
                f"{q['percent']:.2f}%" if isinstance(q["percent"], (int, float)) else q["percent"],
                q["updated"],
            )
            existing = None
            for item in self.table.get_children():
                if self.table.item(item, "values")[0] == s:
                    existing = item
                    break
            if existing:
                self.table.item(existing, values=values)
            else:
                self.table.insert("", tk.END, values=values)


def main():
    root = tk.Tk()
    app = DesktopQuoteApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
