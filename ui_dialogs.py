"""Interactive tkinter dialogs for DualNet Splitter:
- Rule Editor with Live Process Picker, Domain Rules, and Default Outbound
- Live Connections Monitor powered by sing-box local Clash API
"""

import os
import subprocess
import threading
import tkinter as tk
from tkinter import ttk

from engine.bandwidth import format_rate
from engine.tun_manager import RULES_PATH, load_rules, save_rules
from engine.winutil import list_running_processes


def _format_bytes(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{size} B"


def open_rule_editor(app):
    """Open an integrated Rule Editor + Live Process Picker dialog."""
    existing = getattr(app, "_rules_dialog", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return

    c = app.colors
    win = tk.Toplevel(app.root)
    app._rules_dialog = win
    win.title("DualNet — Rule Editor & Live Process Picker")
    win.configure(bg=c["bg"])
    win.geometry("860x580")
    win.minsize(760, 500)

    rules = load_rules()
    down_procs = list(rules.get("download_processes") or [])
    game_procs = list(rules.get("gaming_processes") or [])
    wifi_procs = list(rules.get("wifi_processes") or [])
    down_domains = list(rules.get("download_domains") or [])
    wifi_domains = list(rules.get("wifi_domains") or [])
    default_out = tk.StringVar(value=str(rules.get("default_outbound") or "wifi").lower())
    search_var = tk.StringVar()

    # Header bar
    hdr = tk.Frame(win, bg=c["panel"], padx=14, pady=10)
    hdr.pack(fill="x")
    tk.Label(
        hdr,
        text="RULE EDITOR & LIVE PROCESS PICKER",
        bg=c["panel"],
        fg=c["ink"],
        font=("Segoe UI Semibold", 12),
    ).pack(side="left")

    def open_raw_json():
        try:
            os.startfile(RULES_PATH)
        except OSError:
            subprocess.Popen(["notepad.exe", RULES_PATH], creationflags=0)

    tk.Button(
        hdr,
        text="Buka JSON Manual",
        command=open_raw_json,
        bg=c["bg"],
        fg=c["ink"],
        relief="solid",
        bd=1,
        padx=10,
        pady=3,
    ).pack(side="right")

    # Main 2-column area
    body = tk.Frame(win, bg=c["bg"], padx=14, pady=10)
    body.pack(fill="both", expand=True)
    body.columnconfigure(0, weight=1)
    body.columnconfigure(1, weight=2)
    body.rowconfigure(0, weight=1)

    # Left: Running Processes
    left = tk.Frame(body, bg=c["panel"], padx=10, pady=10, highlightbackground=c["line"], highlightthickness=1)
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
    tk.Label(left, text="Aplikasi Aktif (Live)", bg=c["panel"], fg=c["ink"], font=("Segoe UI Semibold", 10)).pack(anchor="w")

    search_row = tk.Frame(left, bg=c["panel"])
    search_row.pack(fill="x", pady=(6, 6))
    search_entry = tk.Entry(search_row, textvariable=search_var, bg=c["bg"], fg=c["ink"], insertbackground=c["ink"])
    search_entry.pack(side="left", fill="x", expand=True)

    proc_list = tk.Listbox(left, bg=c["bg"], fg=c["ink"], selectbackground=c["blue"], selectforeground=c["on_accent"], bd=0)
    proc_list.pack(fill="both", expand=True, pady=(0, 8))

    all_running = []

    def refresh_processes():
        nonlocal all_running
        all_running = list_running_processes()
        filter_processes()

    def filter_processes(*_):
        q = search_var.get().strip().lower()
        proc_list.delete(0, tk.END)
        for name in all_running:
            if not q or q in name.lower():
                proc_list.insert(tk.END, name)

    search_var.trace_add("write", filter_processes)
    tk.Button(search_row, text="↻", command=refresh_processes, bg=c["bg"], fg=c["ink"], bd=1, width=3).pack(side="right", padx=(4, 0))

    # Right: Rule Lists + Domains
    right = tk.Frame(body, bg=c["bg"])
    right.grid(row=0, column=1, sticky="nsew")
    right.columnconfigure(0, weight=1)
    right.columnconfigure(1, weight=1)
    right.rowconfigure(0, weight=2)
    right.rowconfigure(1, weight=1)

    def make_list_panel(parent, title, items, row, col, padx=(0, 0)):
        frame = tk.Frame(parent, bg=c["panel"], padx=8, pady=8, highlightbackground=c["line"], highlightthickness=1)
        frame.grid(row=row, column=col, sticky="nsew", padx=padx, pady=(0, 8))
        top_row = tk.Frame(frame, bg=c["panel"])
        top_row.pack(fill="x")
        tk.Label(top_row, text=title, bg=c["panel"], fg=c["ink"], font=("Segoe UI Semibold", 9)).pack(side="left")

        lb = tk.Listbox(frame, bg=c["bg"], fg=c["ink"], selectbackground=c["blue"], selectforeground=c["on_accent"], bd=0)
        lb.pack(fill="both", expand=True, pady=(4, 4))
        for item in items:
            lb.insert(tk.END, item)

        def remove_selected():
            sel = lb.curselection()
            if sel:
                lb.delete(sel[0])

        tk.Button(top_row, text="Hapus", command=remove_selected, bg=c["bg"], fg=c["red"], bd=0, padx=6).pack(side="right")
        return lb

    lb_down = make_list_panel(right, "Download → LAN (Ethernet)", down_procs, 0, 0, padx=(0, 6))
    lb_game = make_list_panel(right, "Gaming / Prioritas → Wi-Fi / WARP", game_procs, 0, 1, padx=(6, 0))

    def add_selected_to(target_lb, other_lb):
        sel = proc_list.curselection()
        if not sel:
            return
        name = proc_list.get(sel[0])
        existing_items = [target_lb.get(i).lower() for i in range(target_lb.size())]
        if name.lower() not in existing_items:
            target_lb.insert(tk.END, name)
        # Remove from opposite list to prevent conflicting rules
        for i in range(other_lb.size() - 1, -1, -1):
            if other_lb.get(i).lower() == name.lower():
                other_lb.delete(i)

    btn_pick = tk.Frame(left, bg=c["panel"])
    btn_pick.pack(fill="x")
    tk.Button(
        btn_pick,
        text="+ Ke LAN (Download)",
        command=lambda: add_selected_to(lb_down, lb_game),
        bg=c["lime"],
        fg=c["on_lime"],
        bd=0,
        padx=8,
        pady=5,
    ).pack(side="left", fill="x", expand=True, padx=(0, 4))
    tk.Button(
        btn_pick,
        text="+ Ke Wi-Fi (Game)",
        command=lambda: add_selected_to(lb_game, lb_down),
        bg=c["blue"],
        fg=c["on_accent"],
        bd=0,
        padx=8,
        pady=5,
    ).pack(side="right", fill="x", expand=True, padx=(4, 0))

    # Bottom right: Domains + Default Outbound
    dom_frame = tk.Frame(right, bg=c["panel"], padx=10, pady=8, highlightbackground=c["line"], highlightthickness=1)
    dom_frame.grid(row=1, column=0, columnspan=2, sticky="nsew")
    tk.Label(
        dom_frame,
        text="Domain Download → LAN (pisahkan koma, mis: drive.google.com, mediafire.com):",
        bg=c["panel"],
        fg=c["ink"],
        font=("Segoe UI", 9),
    ).pack(anchor="w")
    down_dom_entry = tk.Entry(dom_frame, bg=c["bg"], fg=c["ink"], insertbackground=c["ink"])
    down_dom_entry.insert(0, ", ".join(down_domains))
    down_dom_entry.pack(fill="x", pady=(2, 6))

    tk.Label(
        dom_frame,
        text="Domain Prioritas → Wi-Fi (pisahkan koma, opsional):",
        bg=c["panel"],
        fg=c["ink"],
        font=("Segoe UI", 9),
    ).pack(anchor="w")
    wifi_dom_entry = tk.Entry(dom_frame, bg=c["bg"], fg=c["ink"], insertbackground=c["ink"])
    wifi_dom_entry.insert(0, ", ".join(wifi_domains))
    wifi_dom_entry.pack(fill="x", pady=(2, 6))

    def_row = tk.Frame(dom_frame, bg=c["panel"])
    def_row.pack(fill="x", pady=(2, 0))
    tk.Label(def_row, text="Jalur Default (selain daftar di atas):", bg=c["panel"], fg=c["ink"], font=("Segoe UI Semibold", 9)).pack(side="left")
    tk.Radiobutton(def_row, text="Wi-Fi / WARP", variable=default_out, value="wifi", bg=c["panel"], fg=c["ink"], selectcolor=c["bg"]).pack(side="left", padx=(10, 6))
    tk.Radiobutton(def_row, text="LAN (Ethernet)", variable=default_out, value="lan", bg=c["panel"], fg=c["ink"], selectcolor=c["bg"]).pack(side="left")

    # Footer actions
    footer = tk.Frame(win, bg=c["panel"], padx=14, pady=10)
    footer.pack(fill="x")

    def save_and_apply():
        new_rules = dict(rules)
        new_rules["download_processes"] = [lb_down.get(i) for i in range(lb_down.size())]
        new_rules["gaming_processes"] = [lb_game.get(i) for i in range(lb_game.size())]
        new_rules["wifi_processes"] = wifi_procs
        new_rules["download_domains"] = [d.strip() for d in down_dom_entry.get().split(",") if d.strip()]
        new_rules["wifi_domains"] = [d.strip() for d in wifi_dom_entry.get().split(",") if d.strip()]
        new_rules["default_outbound"] = default_out.get() if default_out.get() in ("wifi", "lan") else "wifi"
        save_rules(new_rules)
        app.tun.reload_rules()
        if app.tun.is_running and not app.busy.get("tun"):
            app.reload_tun("rules_saved")
            app.notify("Rules disimpan & sedang diterapkan ulang ke TUN...", "progress")
        else:
            app.notify("Rules berhasil disimpan ke routing_rules.json.", "success")
        win.destroy()

    tk.Button(footer, text="Batal", command=win.destroy, bg=c["bg"], fg=c["ink"], bd=1, padx=14, pady=5).pack(side="right", padx=(8, 0))
    tk.Button(
        footer,
        text="Simpan & Terapkan ke TUN",
        command=save_and_apply,
        bg=c["blue"],
        fg=c["on_accent"],
        bd=0,
        padx=16,
        pady=5,
        font=("Segoe UI Semibold", 9),
    ).pack(side="right")

    refresh_processes()


def open_live_connections(app):
    """Open a real-time per-app connection monitor powered by sing-box Clash API."""
    existing = getattr(app, "_conn_dialog", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return

    c = app.colors
    win = tk.Toplevel(app.root)
    app._conn_dialog = win
    win.title("DualNet — Live Connections (Per-App Monitor)")
    win.configure(bg=c["bg"])
    win.geometry("820x480")
    win.minsize(680, 380)

    hdr = tk.Frame(win, bg=c["panel"], padx=14, pady=10)
    hdr.pack(fill="x")
    summary_lbl = tk.Label(
        hdr,
        text="Memuat koneksi aktif dari sing-box...",
        bg=c["panel"],
        fg=c["ink"],
        font=("Segoe UI Semibold", 10),
    )
    summary_lbl.pack(side="left")

    filter_var = tk.StringVar()
    tk.Entry(hdr, textvariable=filter_var, width=22, bg=c["bg"], fg=c["ink"], insertbackground=c["ink"]).pack(side="right")
    tk.Label(hdr, text="Filter:", bg=c["panel"], fg=c["dim"], font=("Segoe UI", 9)).pack(side="right", padx=(0, 6))

    cols = ("process", "outbound", "network", "host", "download", "upload")
    tree = ttk.Treeview(win, columns=cols, show="headings")
    headings = {
        "process": ("Aplikasi", 160),
        "outbound": ("Jalur", 110),
        "network": ("Proto", 60),
        "host": ("Tujuan", 280),
        "download": ("Download", 90),
        "upload": ("Upload", 90),
    }
    for col, (label, width) in headings.items():
        tree.heading(col, text=label)
        tree.column(col, width=width, anchor="w" if col in ("process", "host", "outbound") else "e")
    tree.pack(fill="both", expand=True, padx=12, pady=10)

    state = {"alive": True, "conns": []}

    def on_close():
        state["alive"] = False
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", on_close)

    def fetch_loop():
        if not state["alive"]:
            return
        if not app.tun.is_running:
            state["conns"] = []
        else:
            state["conns"] = app.tun.get_active_connections(timeout=1.0)
        if state["alive"]:
            win.after(0, render)

    def render():
        if not state["alive"] or not win.winfo_exists():
            return
        conns = state["conns"]
        q = filter_var.get().strip().lower()
        lan_cnt = sum(1 for x in conns if x["outbound"] == "lan_out")
        wifi_cnt = sum(1 for x in conns if x["outbound"] in ("wifi_out", "wifi_direct_out"))
        local_cnt = sum(1 for x in conns if x["outbound"] == "direct_local")
        if not app.tun.is_running:
            summary_lbl.config(text="TUN Mode OFF — Aktifkan TUN untuk melihat koneksi real-time.")
        else:
            summary_lbl.config(text=f"Aktif: {len(conns)} koneksi  ·  LAN: {lan_cnt}  ·  Wi-Fi/WARP: {wifi_cnt}  ·  Lokal: {local_cnt}")

        tree.delete(*tree.get_children())
        shown = sorted(conns, key=lambda x: x["download"] + x["upload"], reverse=True)
        for item in shown:
            if q and q not in item["process"].lower() and q not in item["host"].lower() and q not in item["outbound"].lower():
                continue
            tree.insert("", tk.END, values=(
                item["process"],
                item["outbound"],
                item["network"],
                item["host"],
                _format_bytes(item["download"]),
                _format_bytes(item["upload"]),
            ))
        win.after(1500, lambda: threading.Thread(target=fetch_loop, daemon=True).start())

    threading.Thread(target=fetch_loop, daemon=True).start()
