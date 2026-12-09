"""Pick the OBS Virtual Camera as the capture source.

The virtual camera keeps sending OBS's picture even when the projector window is
covered or minimized (OBS stops drawing a projector nobody can see).
"""
import base64
import sys

import cv2

MAX_CAMERAS = 6


def backend():
    return cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY


def camera_names():
    """Camera names in DirectShow order (= the index cv2 uses with CAP_DSHOW), if known."""
    if sys.platform != "win32":
        return []
    try:
        from pygrabber.dshow_graph import FilterGraph
        return list(FilterGraph().get_input_devices())
    except Exception:
        return []


def open_camera(index, width=1920, height=1080):
    cap = cv2.VideoCapture(index, backend())
    if not cap.isOpened():
        cap.release()
        return None
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    return cap


def probe():
    """[{index, name, size, frame}] for every camera that gives a picture."""
    names = camera_names()
    found = []
    count = max(MAX_CAMERAS, len(names))
    for i in range(count):
        cap = open_camera(i)
        if cap is None:
            if i >= len(names):
                break
            continue
        frame = None
        for _ in range(5):                 # the first frames can be empty
            ok, f = cap.read()
            if ok and f is not None:
                frame = f
        cap.release()
        if frame is None:
            continue
        name = names[i] if i < len(names) else f"Camera {i}"
        found.append({"index": i, "name": name, "size": (frame.shape[1], frame.shape[0]), "frame": frame})
    return found


def is_obs(cam):
    return "obs" in cam["name"].lower()


def pick_camera(current=None):
    """Dialog with a preview of each camera. Returns the chosen index or None."""
    import tkinter as tk
    from region_picker import make_dpi_aware
    make_dpi_aware()

    root = tk.Tk()
    root.title("Use OBS Virtual Camera")
    root.configure(bg="#1e1e1e", padx=14, pady=10)
    root.attributes("-topmost", True)
    fg, bg = "white", "#1e1e1e"
    msg = tk.Label(root, text="Looking for cameras...", fg=fg, bg=bg, font=("Segoe UI", 10), justify="left")
    msg.pack(anchor="w")
    root.update()

    cams = probe()
    result = {"index": None}
    if not cams:
        msg.config(text="No camera found.\n\nIn OBS: Controls -> Start Virtual Camera, then try again.")
        tk.Button(root, text="OK", command=root.destroy, bg="#333", fg=fg, relief="flat",
                  padx=12).pack(anchor="e", pady=(10, 0))
        root.mainloop()
        return None

    msg.config(text="Pick the camera that shows the game PC's screen (OBS Virtual Camera).\n"
                    "In OBS it must be started: Controls -> Start Virtual Camera.")
    choice = tk.IntVar(value=next((c["index"] for c in cams if is_obs(c)),
                                  current if any(c["index"] == current for c in cams) else cams[0]["index"]))
    images = []                             # keep references, or tk drops the pictures
    grid = tk.Frame(root, bg=bg)
    grid.pack(anchor="w", pady=8)
    for n, cam in enumerate(cams):
        f = cam["frame"]
        thumb = cv2.resize(f, (240, max(1, round(240 * f.shape[0] / f.shape[1]))), interpolation=cv2.INTER_AREA)
        ok, png = cv2.imencode(".png", thumb)
        img = tk.PhotoImage(data=base64.b64encode(png.tobytes()).decode()) if ok else None
        images.append(img)
        cell = tk.Frame(grid, bg=bg, padx=6, pady=4)
        cell.grid(row=n // 3, column=n % 3, sticky="n")
        tk.Label(cell, image=img, bg=bg).pack()
        w, h = cam["size"]
        tk.Radiobutton(cell, text=f"{cam['name']}  ({w}x{h})", variable=choice, value=cam["index"],
                       fg=fg, bg=bg, selectcolor="#2b2b2b", activebackground=bg,
                       activeforeground=fg).pack(anchor="w")

    def ok():
        result["index"] = choice.get()
        root.destroy()

    row = tk.Frame(root, bg=bg)
    row.pack(anchor="e")
    for text, cmd in (("Use this camera", ok), ("Cancel", root.destroy)):
        tk.Button(row, text=text, command=cmd, bg="#333", fg=fg, relief="flat",
                  padx=10, pady=3).pack(side="left", padx=(6, 0))
    root.bind("<Return>", lambda e: ok())
    root.bind("<Escape>", lambda e: root.destroy())
    root.focus_force()
    root.mainloop()
    return result["index"]


if __name__ == "__main__":
    print(pick_camera())
