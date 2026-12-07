"""Live monitor window: shows what the bot sees and lets you control it.

Boxes:  green = positive, red = negative, grey = zero/empty, yellow = can't read.
Buttons: blue = found, orange = the one it will press next, dark red X = not available.
"""
from pathlib import Path
import threading

import cv2
import numpy as np

from paths import DATA_DIR, RESOURCE_DIR

WIN = "Flame - Combat Power Reset"
WIDTH, HEIGHT = 1440, 772
DEFAULT_SIZE = (1200, round(1200 * HEIGHT / WIDTH))
CAPTURE = (451, 36, 538, 373)
PANEL = (308, 424, 824, 294)
WHITE = (247, 230, 251)
DIM = (200, 167, 203)
PINK = (187, 113, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX
MODES = ["auto", "x1", "x3"]

COLORS = {
    "positive": (80, 220, 80),
    "negative": (70, 70, 230),
    "zero": (170, 170, 170),
    "empty": (110, 110, 110),
    "unknown": (0, 220, 255),
}


class State:
    """Everything shared between the bot thread and the monitor window."""

    def __init__(self, mode="auto", running=False, max_resets=200, limit_on=True,
                 line_target="off", stop_cp=True, lines_need_cp=False, reset_by="keys",
                 line_pick=None, line_ordered=False):
        self.lock = threading.Lock()
        self.frame = None
        self.det = None
        self.results = []
        self.next_button = None       # "x1" / "x3" / None
        self.mode = mode
        self.running = running
        self.quit = False
        self.resets = 0               # total resets since the program started
        self.run_resets = 0           # resets since the last START
        self.max_resets = max_resets  # pause after this many resets per run
        self.limit_on = limit_on      # False = no max, keep going until a positive
        self.line_target = line_target  # cube lines to stop on (see lines.TARGETS)
        self.stop_cp = stop_cp        # stop on a Combat Power gain
        self.lines_need_cp = lines_need_cp  # the line target only counts together with a CP gain
        self.line_pick = list(line_pick or ["att", "att", "att"])  # for line_target "pick"
        self.line_ordered = line_ordered    # picked lines must be in that order
        self.lines_seen = ""          # last AFTER lines read, for the info line
        self.reset_by = reset_by      # "keys" (Space + Enter) or "click" (mouse on Reset)
        self.n_x1 = self.n_x3 = 0     # total resets by button
        self.spent_run = 0            # mesos spent since the last START
        self.spent_total = 0          # mesos spent since the program started
        self.run_finished = True      # next START begins a new run (counters from 0)
        self.status = "Starting..."
        self.message = ""
        self.exclude = None           # monitor window rect on the desktop (x, y, w, h)
        self.capture_name = ""        # what's being captured, for the info line
        self.capture_using = None     # window capture: "window" (direct) or "screen" (grab)
        self.new_source = None        # a new capture source for the bot thread to switch to

    def set(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def toggle_running(self):
        with self.lock:
            self.running = not self.running
            self.message = "Started" if self.running else "Paused"

    def toggle_limit(self):
        with self.lock:
            self.limit_on = not self.limit_on
            self.message = "Max resets ON" if self.limit_on else "Max resets OFF - runs until a positive"

    def cycle_target(self):
        import lines
        with self.lock:
            self.line_target = lines.ORDER[(lines.ORDER.index(self.line_target) + 1) % len(lines.ORDER)]
            self.message = f"Line target: {lines.target_label(self.line_target, self.line_pick)}"

    def toggle_reset_by(self):
        with self.lock:
            self.reset_by = "click" if self.reset_by == "keys" else "keys"
            self.message = ("Reset with Space + Enter" if self.reset_by == "keys"
                            else "Reset by clicking the Reset button")

    def toggle_stop_cp(self):
        with self.lock:
            self.stop_cp = not self.stop_cp
            self.message = "Stops on a Combat Power gain" if self.stop_cp else "Combat Power gains alone don't stop it"

    def toggle_need_cp(self):
        with self.lock:
            self.lines_need_cp = not self.lines_need_cp
            self.message = ("Lines only count together with a CP gain" if self.lines_need_cp
                            else "Lines count on their own")

    def change_max(self, delta):
        with self.lock:
            self.max_resets = max(1, self.max_resets + delta)

    def new_run(self):
        with self.lock:
            self.run_resets = 0
            self.spent_run = 0

    def add_reset(self, which, cost):
        with self.lock:
            self.resets += 1
            self.run_resets += 1
            self.spent_run += cost
            self.spent_total += cost
            if which == "x3":
                self.n_x3 += 1
            else:
                self.n_x1 += 1

    def cycle_mode(self):
        with self.lock:
            self.mode = MODES[(MODES.index(self.mode) + 1) % len(MODES)]
            self.message = f"Mode: {self.mode.upper()}"


def _label(img, text, org, color, scale=0.5, thick=1):
    """Text on a solid dark tag so it's readable over the game."""
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)
    x, y = int(org[0]), int(org[1])
    pad = max(2, int(3 * scale))
    cv2.rectangle(img, (x, y - th - pad), (x + tw + 2 * pad, y + base + pad), (15, 15, 15), -1)
    cv2.rectangle(img, (x, y - th - pad), (x + tw + 2 * pad, y + base + pad), color, 1)
    cv2.putText(img, text, (x + pad, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)


def fmt_result(r):
    if r["kind"] == "empty":
        return "-"
    if r["value"] is None:
        return f"? {r['text']}"
    return f"{r['sign'] or ''}{r['value']:,}"


def rounded(image, box, radius, fill, border=None, thickness=1):
    x, y, w, h = box
    if border is not None:
        rounded(image, box, radius, border)
        x, y = x + thickness, y + thickness
        w, h = w - 2 * thickness, h - 2 * thickness
        radius -= thickness
    right, bottom = x + w - 1, y + h - 1
    cv2.rectangle(image, (x + radius, y), (right - radius, bottom), fill, -1)
    cv2.rectangle(image, (x, y + radius), (right, bottom - radius), fill, -1)
    for cx in (x + radius, right - radius):
        for cy in (y + radius, bottom - radius):
            cv2.circle(image, (cx, cy), radius, fill, -1, cv2.LINE_AA)


def write(image, text, x, baseline, color=WHITE, scale=0.48, *, center=False, max_width=None):
    thickness = 2 if scale >= 0.64 else 1
    width = cv2.getTextSize(text, FONT, scale, thickness)[0][0]
    if max_width is not None and width > max_width:
        while text and cv2.getTextSize(text + "...", FONT, scale, thickness)[0][0] > max_width:
            text = text[:-1]
        text += "..."
        width = cv2.getTextSize(text, FONT, scale, thickness)[0][0]
    cv2.putText(image, text, (x - width // 2 if center else x, baseline), FONT, scale, color, thickness, cv2.LINE_AA)


def load_artwork():
    for folder in dict.fromkeys((DATA_DIR, RESOURCE_DIR)):
        for name in ("flame-reference", "flame-theme"):
            for extension in ("png", "webp", "jpg", "jpeg"):
                path = Path(folder) / f"{name}.{extension}"
                try:
                    data = path.read_bytes()
                except OSError:
                    continue
                art = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR) if data else None
                if art is None:
                    continue
                height, width = art.shape[:2]
                if name == "flame-reference":
                    # The pink reference includes a title bar above the application canvas.
                    if height / width > 0.55:
                        art = art[round(width * 44 / 1672):]
                return art, name == "flame-reference"
    return None, False


def make_backdrop(art, reference, width, height):
    if art is not None:
        source_h, source_w = art.shape[:2]
        scale = max(width / source_w, height / source_h)
        size = (width, height) if reference else (round(source_w * scale), round(source_h * scale))
        interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        resized = cv2.resize(art, size, interpolation=interpolation)
        left = (resized.shape[1] - width) // 2
        top = (resized.shape[0] - height) // 2
        return resized[top:top + height, left:left + width].copy()

    y, x = np.ogrid[:height, :width]
    glow = np.exp(-((x / width - 0.5) / 0.375) ** 2 - ((y / height - 0.52) / 0.52) ** 2)
    return (np.array([36, 15, 31]) + glow[:, :, None] * np.array([49, 20, 73])).astype(np.uint8)


class Monitor:
    def __init__(self, state, can_act=True, on_pick_window=None):
        self.state = state
        self.can_act = can_act
        self.on_pick_window = on_pick_window   # opens the window list (runs in pump, not in a click)
        self.pick_requested = False
        self.lines_requested = False
        self.buttons = []  # (x0, y0, x1, y1, action)
        self.artwork, self.reference = load_artwork()
        self.set_viewport(*DEFAULT_SIZE)
        cv2.namedWindow(WIN, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
        cv2.resizeWindow(WIN, *DEFAULT_SIZE)
        cv2.setMouseCallback(WIN, self._on_mouse)

    def pixel(self, x, y):
        return round(x * self.scale_x), round(y * self.scale_y)

    def pixel_box(self, box):
        x, y, w, h = box
        left, top = self.pixel(x, y)
        right, bottom = self.pixel(x + w, y + h)
        return left, top, right - left, bottom - top

    def surface(self, image, box, radius, fill, border=None, thickness=1):
        rounded(image, self.pixel_box(box), max(2, round(radius * self.ui_scale)),
                fill, border, max(1, round(thickness * self.ui_scale)))

    def text(self, image, text, x, y, color=WHITE, scale=0.48, *, center=False, max_width=None):
        x, y = self.pixel(x, y)
        width = round(max_width * self.scale_x) if max_width is not None else None
        write(image, text, x, y, color, scale * self.ui_scale, center=center, max_width=width)

    def set_viewport(self, width, height):
        self.viewport = width, height
        self.scale_x, self.scale_y = width / WIDTH, height / HEIGHT
        self.ui_scale = min(self.scale_x, self.scale_y)
        self.backdrop = make_backdrop(self.artwork, self.reference, width, height)
        _, _, w, h = self.pixel_box(CAPTURE)
        self.capture_mask = np.zeros((h, w), np.uint8)
        inset = max(1, round(3 * self.ui_scale))
        rounded(self.capture_mask, (inset, inset, w - 2 * inset, h - 2 * inset),
                max(2, round(8 * self.ui_scale)), 255)
        self.surface(self.backdrop, CAPTURE, 12, (25, 18, 27), PINK, 3)
        self.surface(self.backdrop, PANEL, 20, (53, 28, 61), PINK, 2)
        px, py, panel_width, _ = PANEL
        cv2.line(self.backdrop, self.pixel(px + 22, py + 54), self.pixel(px + panel_width - 22, py + 54),
                 (102, 61, 116), 1, cv2.LINE_AA)
        self.surface(self.backdrop, (px + 22, py + 166, panel_width - 44, 89), 10,
                     (45, 23, 51), (116, 69, 131))
        if not self.reference:
            self.text(self.backdrop, "FLAME   /   LIVE CAPTURE", CAPTURE[0] + 12, 30, WHITE, 0.57)

    # ------------------------------------------------------------ input
    def _on_mouse(self, event, x, y, flags, param):
        if event != cv2.EVENT_LBUTTONUP:
            return
        for x0, y0, x1, y1, action in self.buttons:
            if x0 <= x <= x1 and y0 <= y <= y1:
                action()
                break

    def pick_lines(self):
        """The line target dialog (runs in pump, not inside a mouse click)."""
        import lines
        from line_picker import pick_lines
        st = self.state
        with st.lock:
            cur = st.line_target, list(st.line_pick), st.line_ordered
        try:
            got = pick_lines(*cur)
        except Exception as e:
            st.set(message=f"Couldn't open the line picker: {e}")
            return
        if got:
            target, pick, ordered = got
            st.set(line_target=target, line_pick=pick, line_ordered=ordered,
                   message=f"Line target: {lines.target_label(target, pick)}")

    def _set_mode(self, m):
        self.state.set(mode=m, message=f"Mode: {m.upper()}")

    def pump(self):
        """Draw one frame and handle keys. Returns False when the user closes it."""
        import time
        now = time.time()
        if now - getattr(self, "last_draw", 0) >= 1 / 15:   # 15 redraws a second is smooth enough
            self.last_draw = now
            self.draw()
        key = cv2.waitKey(30) & 0xFF
        if self.pick_requested:
            self.pick_requested = False
            if self.on_pick_window:
                self.on_pick_window()
        if self.lines_requested:
            self.lines_requested = False
            self.pick_lines()
        if key in (ord("q"), 27):
            self.state.set(quit=True)
        elif key == ord(" ") and self.can_act:
            self.state.toggle_running()
        elif key == ord("m"):
            self.state.cycle_mode()
        elif key in (ord("1"), ord("3"), ord("a")):
            self._set_mode({ord("1"): "x1", ord("3"): "x3", ord("a"): "auto"}[key])
        try:
            if cv2.getWindowProperty(WIN, cv2.WND_PROP_VISIBLE) < 1:
                self.state.set(quit=True)
            rect = cv2.getWindowImageRect(WIN)
            self.state.set(exclude=rect if rect[2] > 0 else None)
            size = rect[2:]
            # Ignore transient dimensions during creation or minimization.
            if size != self.viewport and size[0] >= 320 and size[1] >= 170:
                self.set_viewport(*size)
        except cv2.error:
            pass
        return not self.state.quit

    # ------------------------------------------------------------ drawing
    def draw(self):
        st = self.state
        with st.lock:
            frame, det, results = st.frame, st.det, list(st.results)
            nxt, mode, running = st.next_button, st.mode, st.running
            status, message, capture_name = st.status, st.message, st.capture_name
            using = st.capture_using
            run_resets, max_resets, limit_on = st.run_resets, st.max_resets, st.limit_on
            spent_run, spent_total, n_x1, n_x3 = st.spent_run, st.spent_total, st.n_x1, st.n_x3
            line_target, lines_seen = st.line_target, st.lines_seen
            stop_cp, need_cp = st.stop_cp, st.lines_need_cp
            line_pick, line_ordered = list(st.line_pick), st.line_ordered
            reset_by = st.reset_by

        img = None
        if frame is not None:
            img = frame.copy()
            region = None
            if det is not None:
                t = max(1, int(round(2 * det.scale)))
                fs = 0.5 * max(det.scale, 0.8)
                for i, b in enumerate(det.boxes):
                    r = results[i] if i < len(results) else None
                    col = COLORS[r["kind"]] if r else (200, 200, 200)
                    x, y, w, h = b
                    cv2.rectangle(img, (x, y), (x + w, y + h), col, t)
                    if r:
                        _label(img, fmt_result(r), (x, y + h + int(18 * det.scale)), col, fs, t)
                for name, rect in (("x1", det.x1), ("x3", det.x3)):
                    if rect is None:
                        continue
                    x, y, w, h = rect
                    col = (0, 165, 255) if nxt == name else (255, 160, 60)
                    cv2.rectangle(img, (x, y), (x + w, y + h), col, t * (2 if nxt == name else 1))
                    if nxt == name:
                        _label(img, "NEXT", (x + w - int(50 * det.scale), y - int(6 * det.scale)), col, fs, t)
                for rect, ghost in ((det.x1, det.x1_ghost), (det.x3, det.x3_ghost)):
                    if rect is None and ghost:  # button missing / greyed out: cross it out
                        x, y, w, h = ghost
                        cv2.line(img, (x, y), (x + w, y + h), (40, 40, 200), t)
                        cv2.line(img, (x + w, y), (x, y + h), (40, 40, 200), t)
                region = det.region(margin=60)
                if region and getattr(det, "cube", False):   # show the potential lines too
                    up = int(110 * det.scale)
                    region = (region[0], region[1] - up, region[2], region[3] + up)
            if region:
                x, y, w, h = region
                x0, y0 = max(0, x), max(0, y)
                crop = img[y0:max(y0, y + h), x0:max(x0, x + w)]
                if crop.size:
                    img = crop

        canvas = self.backdrop.copy()
        x, y, w, h = self.pixel_box(CAPTURE)
        inset = max(1, round(4 * self.ui_scale))
        if img is None:
            left, top, width, height = CAPTURE
            self.text(canvas, "Waiting for capture", left + width // 2, top + height // 2 + 5,
                      DIM, center=True)
        else:
            height, width = img.shape[:2]
            scale = min((w - inset * 2) / width, (h - inset * 2) / height)
            size = (max(1, round(width * scale)), max(1, round(height * scale)))
            view = cv2.resize(img, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
            left = x + (w - size[0]) // 2
            top = y + (h - size[1]) // 2
            target = canvas[top:top + size[1], left:left + size[0]]
            mask = self.capture_mask[top - y:top - y + size[1], left - x:left - x + size[0]]
            cv2.copyTo(view, mask, target)

        self.buttons = []
        px, py, W, _ = PANEL

        def button(x, row, label, active, action, w, primary=False):
            y = py + (14, 62, 96, 130)[row]
            h = 35 if row == 0 else 28
            box = (px + x, y, w, h)
            if active or primary:
                self.surface(canvas, (box[0] - 2, y - 2, w + 4, h + 4), 10, (112, 45, 147))
                self.surface(canvas, box, 8, (141, 55, 187), PINK)
            else:
                self.surface(canvas, box, 8, (76, 44, 88), (118, 76, 133))
            self.text(canvas, label, box[0] + w // 2, y + h // 2 + 5, WHITE, center=True)
            left, top, width, height = self.pixel_box(box)
            self.buttons.append((left, top, left + width - 1, top + height - 1, action))
            return x + w + 7

        def text(x, y, s, color=WHITE, scale=0.48, max_width=None):
            self.text(canvas, s, px + x, py + y, color, scale, max_width=max_width)

        def label(row, s):
            text(29, (38, 81, 115, 149)[row], s, DIM)

        C = 158

        # Row 0: start / pause, state, window, quit
        state_txt = "RUNNING" if running else ("VIEW ONLY" if not self.can_act else "PAUSED")
        x = 22
        if self.can_act:
            x = button(x, 0, "PAUSE" if running else "START", running, st.toggle_running, 120, primary=True)
        count = f"{run_resets} / {max_resets} resets" if limit_on else f"{run_resets} resets (no limit)"
        text(x + 9, 38, f"{state_txt}  /  {count}", PINK if running else WHITE, 0.57, W - x - 225)
        x = W - 22 - 74
        button(x, 0, "QUIT", False, lambda: st.set(quit=True), 74)
        if self.on_pick_window:
            button(x - 9 - 104, 0, "WINDOW...", False, lambda: setattr(self, "pick_requested", True), 104)

        # Row 1: how to reset
        label(1, "Reset")
        x = C
        for m, lab in (("auto", "AUTO"), ("x1", "x1"), ("x3", "x3")):
            x = button(x, 1, lab, mode == m, lambda m=m: self._set_mode(m), 54)
        text(x + 8, 81, "using", DIM)
        button(x + 58, 1, "SPACE + ENTER" if reset_by == "keys" else "MOUSE CLICK", True, st.toggle_reset_by, 140)

        # Row 2: max resets
        label(2, "Max resets")
        x = C
        for lab, d in (("-100", -100), ("-10", -10), ("-1", -1)):
            x = button(x, 2, lab, False, lambda d=d: st.change_max(d), 50)
        num = str(max_resets) if limit_on else "-"
        self.text(canvas, num, px + x + 45, py + 115, WHITE if limit_on else DIM, 0.58, center=True, max_width=86)
        x += 90
        for lab, d in (("+1", 1), ("+10", 10), ("+100", 100)):
            x = button(x, 2, lab, False, lambda d=d: st.change_max(d), 50)
        button(x + 6, 2, "LIMIT ON" if limit_on else "NO LIMIT", limit_on, st.toggle_limit, 96)

        # Row 3: when to stop
        import lines
        label(3, "Stop when")
        x = button(C, 3, "CP GAIN", stop_cp, st.toggle_stop_cp, 92)
        text(x + 4, 149, "or", DIM)
        x = button(x + 28, 3, "LINES: " + lines.target_label(line_target, line_pick), line_target != "off",
                   lambda: setattr(self, "lines_requested", True), 200)
        if line_target != "off":
            button(x, 3, "+ CP GAIN" if need_cp else "LINES ALONE", need_cp, st.toggle_need_cp, 120)

        # Plain-English summary of the stop rule
        rules = []
        if line_target == "pick":
            how = " in that order" if line_ordered else ""
            rules.append(f"lines {lines.pick_label(line_pick)}{how}" + (" together with a CP gain" if need_cp else ""))
        elif line_target != "off":
            tgt = lines.TARGETS[line_target][0].lower()
            n = lines.TARGETS[line_target][2]
            rules.append(f"{tgt} line{'s' if n > 1 else ''}" + (" together with a CP gain" if need_cp else ""))
        if stop_cp:
            rules.insert(0, "a CP gain")
        rule = " OR ".join(rules) if rules else ("the reset limit" if limit_on else "manual pause")
        text(36, 188, f"Stops on: {rule}" + ("  (cube window only)" if line_target != "off" else ""),
             PINK, max_width=W - 72)
        text(36, 208, f"Status: {status}", max_width=W - 72)
        text(36, 228, message, (142, 220, 255), max_width=W - 72)
        if line_target != "off":
            text(36, 248, f"AFTER lines: {lines_seen or '-'}", DIM, max_width=W - 72)
        how = {"window": " (direct)", "screen": " (screen grab - keep it uncovered)"}.get(using, "")
        text(28, 271, f"Spent {spent_run:,} mesos this run, {spent_total:,} total ({n_x3} x3, {n_x1} x1)"
                      f"   |   {capture_name}{how}", DIM, 0.43, W - 56)
        if limit_on and run_resets > 0:
            progress = round((W - 56) * min(1, run_resets / max_resets))
            cv2.line(canvas, self.pixel(px + 28, py + 280), self.pixel(px + 28 + progress, py + 280),
                     PINK, 2, cv2.LINE_AA)
        cv2.imshow(WIN, canvas)

    def close(self):
        cv2.destroyAllWindows()
