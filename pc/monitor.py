"""Live monitor window: shows what the bot sees and lets you control it.

Boxes:  green = positive, red = negative, grey = zero/empty, yellow = can't read.
Buttons: blue = found, orange = the one it will press next, dark red X = not available.
"""
import threading

import cv2
import numpy as np

WIN = "Flame bot - live monitor"
BAR_H = 296
MIN_W = 800
MAX_W, MAX_H = 1000, 520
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
                 line_target="off", stop_cp=True, lines_need_cp=False, reset_by="keys"):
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
            self.message = f"Line target: {lines.TARGETS[self.line_target][0]}"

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


class Monitor:
    def __init__(self, state, can_act=True, on_pick_window=None):
        self.state = state
        self.can_act = can_act
        self.on_pick_window = on_pick_window   # opens the window list (runs in pump, not in a click)
        self.pick_requested = False
        self.buttons = []  # (x0, y0, x1, y1, action)
        cv2.namedWindow(WIN, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(WIN, self._on_mouse)

    # ------------------------------------------------------------ input
    def _on_mouse(self, event, x, y, flags, param):
        if event != cv2.EVENT_LBUTTONUP:
            return
        for x0, y0, x1, y1, action in self.buttons:
            if x0 <= x <= x1 and y0 <= y <= y1:
                action()

    def _set_mode(self, m):
        self.state.set(mode=m, message=f"Mode: {m.upper()}")

    def pump(self):
        """Draw one frame and handle keys. Returns False when the user closes it."""
        self.draw()
        key = cv2.waitKey(30) & 0xFF
        if self.pick_requested:
            self.pick_requested = False
            if self.on_pick_window:
                self.on_pick_window()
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
            reset_by = st.reset_by

        if frame is None:
            view = np.zeros((200, MIN_W, 3), np.uint8)
        else:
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
                img = img[y0:y + h, x0:x + w]
            k = min(MAX_W / img.shape[1], MAX_H / img.shape[0])
            if region and k > 1.6:
                k = 1.6
            view = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
            if view.shape[1] < MIN_W:
                view = cv2.copyMakeBorder(view, 0, 0, 0, MIN_W - view.shape[1], cv2.BORDER_CONSTANT, value=(20, 20, 20))

        bar = np.full((BAR_H, view.shape[1], 3), 32, np.uint8)
        self.buttons = []
        oy = view.shape[0]
        W = bar.shape[1]
        FONT = cv2.FONT_HERSHEY_SIMPLEX
        GREEN, GREY, WHITE, DIM = (70, 140, 60), (66, 66, 66), (255, 255, 255), (165, 165, 165)

        def tw(s, scale=0.5):
            return cv2.getTextSize(s, FONT, scale, 1)[0][0]

        def button(x, row, label, active, action, w=None):
            w = w or tw(label) + 22
            y0 = 8 + row * 40
            y1 = y0 + 30
            cv2.rectangle(bar, (x, y0), (x + w, y1), GREEN if active else GREY, -1)
            cv2.rectangle(bar, (x, y0), (x + w, y1), (120, 120, 120), 1)
            cv2.putText(bar, label, (x + (w - tw(label)) // 2, y0 + 20), FONT, 0.5, WHITE, 1, cv2.LINE_AA)
            self.buttons.append((x, oy + y0, x + w, oy + y1, action))
            return x + w + 6

        def text(x, y, s, color=(205, 205, 205), scale=0.5):
            cv2.putText(bar, s, (x, y), FONT, scale, color, 1, cv2.LINE_AA)

        def label(row, s):
            text(14, 8 + row * 40 + 20, s, DIM)

        C = 120                      # where the controls start, after the row labels

        # Row 0: start / pause, state, window, quit
        state_txt = "RUNNING" if running else ("VIEW ONLY" if not self.can_act else "PAUSED")
        x = 14
        if self.can_act:
            x = button(x, 0, "PAUSE" if running else "START", running, st.toggle_running, 92)
        count = f"{run_resets} / {max_resets} resets" if limit_on else f"{run_resets} resets (no limit)"
        text(x + 10, 28, f"{state_txt}  -  {count}", (120, 230, 120) if running else WHITE, 0.55)
        x = W - 14 - 64
        button(x, 0, "QUIT", False, lambda: st.set(quit=True), 64)
        if self.on_pick_window:
            button(x - 6 - 100, 0, "WINDOW...", False, lambda: setattr(self, "pick_requested", True), 100)

        # Row 1: how to reset
        label(1, "Reset")
        x = C
        for m, lab in (("auto", "AUTO"), ("x1", "x1"), ("x3", "x3")):
            x = button(x, 1, lab, mode == m, lambda m=m: self._set_mode(m), 54)
        text(x + 8, 68, "using", DIM)
        button(x + 58, 1, "SPACE + ENTER" if reset_by == "keys" else "MOUSE CLICK", True, st.toggle_reset_by, 140)

        # Row 2: max resets
        label(2, "Max resets")
        x = C
        for lab, d in (("-100", -100), ("-10", -10), ("-1", -1)):
            x = button(x, 2, lab, False, lambda d=d: st.change_max(d), 50)
        num = str(max_resets) if limit_on else "-"
        text(x + (70 - tw(num, 0.6)) // 2, 109, num, WHITE if limit_on else DIM, 0.6)
        x += 70
        for lab, d in (("+1", 1), ("+10", 10), ("+100", 100)):
            x = button(x, 2, lab, False, lambda d=d: st.change_max(d), 50)
        button(x + 6, 2, "LIMIT ON" if limit_on else "NO LIMIT", limit_on, st.toggle_limit, 96)

        # Row 3: when to stop
        import lines
        label(3, "Stop when")
        x = button(C, 3, "CP GAIN", stop_cp, st.toggle_stop_cp, 92)
        text(x + 4, 148, "or", DIM)
        x = button(x + 28, 3, "LINES: " + lines.TARGETS[line_target][0], line_target != "off",
                   st.cycle_target, 170)
        if line_target != "off":
            button(x, 3, "+ CP GAIN" if need_cp else "LINES ALONE", need_cp, st.toggle_need_cp, 120)

        # Plain-English summary of the stop rule
        tgt = lines.TARGETS[line_target][0].lower()
        rules = []
        if line_target != "off":
            n = lines.TARGETS[line_target][2]
            rules.append(f"{tgt} line{'s' if n > 1 else ''}" + (" together with a CP gain" if need_cp else ""))
        if stop_cp:
            rules.insert(0, "a CP gain")
        rule = " OR ".join(rules) if rules else "nothing - only Max resets will stop it"
        text(14, 186, f"Stops on: {rule}" + ("   (lines are read on the cube window only)"
                                              if line_target != "off" else ""), (120, 220, 255))
        cv2.line(bar, (14, 196), (W - 14, 196), (70, 70, 70), 1)

        # Info
        text(14, 218, f"Status: {status}"[:110])
        text(14, 240, message[:110], (0, 220, 255))
        if line_target != "off":
            text(14, 262, f"AFTER lines: {lines_seen or '-'}"[:110], DIM)
        how = {"window": " (direct)", "screen": " (screen grab - keep it uncovered)"}.get(using, "")
        text(14, 284, f"Spent {spent_run:,} mesos this run, {spent_total:,} total ({n_x3} x3, {n_x1} x1)"
                      f"   |   {capture_name}{how}"[:118], (130, 130, 130), 0.4)
        cv2.imshow(WIN, np.vstack([view, bar]))

    def close(self):
        cv2.destroyAllWindows()
