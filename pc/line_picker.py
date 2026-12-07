"""Dialog for the cube line target: Drop/Meso counts, or three picked lines
(e.g. ATT / BOSS / ATT for a secondary)."""
import lines

BG, FIELD, ACCENT, TEXT = "#2a1630", "#3d2046", "#bb3fd0", "#f7e6fb"


def pick_lines(target="off", pick=None, ordered=False):
    """Returns (target, pick, ordered), or None when cancelled."""
    import tkinter as tk
    from tkinter import ttk
    from region_picker import make_dpi_aware
    make_dpi_aware()

    pick = list(pick or ["att", "att", "att"])
    keys = list(lines.LINE_TYPES)
    names = [lines.LINE_TYPES[k][1] for k in keys]
    targets = [t for t in lines.ORDER]
    target_names = [("Pick 3 lines (below)" if t == "pick" else lines.TARGETS[t][0].title())
                    for t in targets]

    root = tk.Tk()
    root.title("Cube line target")
    root.configure(bg=BG, padx=16, pady=12)
    root.attributes("-topmost", True)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT,
                    arrowcolor=TEXT, bordercolor=ACCENT, lightcolor=FIELD, darkcolor=FIELD)
    style.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", TEXT)])
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    font = ("Segoe UI", 10)

    def label(parent, text, **kw):
        kw.setdefault("fg", TEXT)
        return tk.Label(parent, text=text, bg=BG, font=font, **kw)

    label(root, "Stop when the AFTER lines are:").grid(row=0, column=0, columnspan=2, sticky="w")
    target_box = ttk.Combobox(root, values=target_names, state="readonly", width=40, font=font)
    target_box.current(targets.index(target) if target in targets else 0)
    target_box.grid(row=1, column=0, columnspan=2, sticky="we", pady=(4, 10))

    label(root, "Preset:").grid(row=2, column=0, sticky="w")
    preset_box = ttk.Combobox(root, values=["(choose)"] + list(lines.PRESETS), state="readonly",
                              width=32, font=font)
    preset_box.current(0)
    preset_box.grid(row=2, column=1, sticky="we", pady=2)

    line_boxes = []
    for i in range(3):
        label(root, f"Line {i + 1}:").grid(row=3 + i, column=0, sticky="w")
        box = ttk.Combobox(root, values=names, state="readonly", width=32, font=font)
        box.current(keys.index(pick[i]) if pick[i] in keys else 0)
        box.grid(row=3 + i, column=1, sticky="we", pady=2)
        line_boxes.append(box)

    order_var = tk.BooleanVar(value=ordered)
    order = tk.Checkbutton(root, text="Lines must be in this exact order", variable=order_var,
                           bg=BG, fg=TEXT, selectcolor=FIELD, activebackground=BG,
                           activeforeground=TEXT, font=font)
    order.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))
    hint = label(root, "", justify="left", fg="#c8a7cb")
    hint.grid(row=7, column=0, columnspan=2, sticky="w", pady=(4, 8))

    def chosen_target():
        return targets[target_box.current()]

    def refresh(_=None):
        on = chosen_target() == "pick"
        for w in line_boxes + [preset_box]:
            w.configure(state="readonly" if on else "disabled")
        order.configure(state="normal" if on else "disabled")
        if on:
            p = [keys[b.current()] for b in line_boxes]
            how = "in this order" if order_var.get() else "in any order"
            hint.configure(text=f"Stops on {lines.pick_label(p)} {how}.\n"
                                "\"Any line\" = that line can be anything.")
        else:
            hint.configure(text="Counts Item Drop / Mesos lines.\n"
                                "Choose \"Pick 3 lines\" to pick each line yourself.")

    def use_preset(_=None):
        name = preset_box.get()
        if name in lines.PRESETS:
            for box, k in zip(line_boxes, lines.PRESETS[name]):
                box.current(keys.index(k))
        refresh()

    result = {}

    def ok(_=None):
        result["value"] = (chosen_target(), [keys[b.current()] for b in line_boxes], order_var.get())
        root.destroy()

    target_box.bind("<<ComboboxSelected>>", refresh)
    preset_box.bind("<<ComboboxSelected>>", use_preset)
    for b in line_boxes:
        b.bind("<<ComboboxSelected>>", refresh)
    order_var.trace_add("write", lambda *a: refresh())

    row = tk.Frame(root, bg=BG)
    row.grid(row=8, column=0, columnspan=2, sticky="e")
    for text, cmd, bg in (("Cancel", root.destroy, FIELD), ("Use these lines", ok, ACCENT)):
        tk.Button(row, text=text, command=cmd, bg=bg, fg="white", relief="flat", font=font,
                  padx=12, pady=3, activebackground=ACCENT).pack(side="left", padx=(6, 0))
    root.bind("<Return>", ok)
    root.bind("<Escape>", lambda e: root.destroy())
    refresh()
    root.focus_force()
    root.mainloop()
    return result.get("value")


if __name__ == "__main__":
    print(pick_lines())
