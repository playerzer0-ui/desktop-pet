"""Her sprite on the desktop and how she moves: everything squashes and stretches (walking hops, a squish
while she talks, mood-based breathing, one-off moves for her *actions*). She arrives out of a portal, leaves
as glowing motes, and wanders along the bottom of the screen when nobody's talking.
"""
import math, os, random, time
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget
from desktop import moves, painting

SCALE = 2                    # 64px sprites drawn at SCALE times their size, crisp (no smoothing)
SIZE = 64 * SCALE
W, H = SIZE + 80, SIZE + 60  # the window is a little bigger than her, so stretching and hopping never clip
FEET = H - 8                 # where her feet touch the floor, inside the window

WALK_SPEED = 60              # pixels per second
STEP = 0.34                  # seconds per hop
HOP = 10                     # how high each hop goes, in pixels
SQUASH = 0.11                # how much a hop squashes / stretches her
IDLE_SECONDS = (4, 12)       # how long she stands around before wandering again
IDLE_ANIM_CHANCE = 0.45      # chance to play an idle animation instead of wandering (when she has any)
IDLE_EMOTE_EVERY = 2.6       # seconds between repeated emotes during an idle animation
GRAVITY = 2600               # pixels per second², when she's dropped

PORTAL_OPEN = 0.5            # seconds for the portal to swirl open when the app starts
PORTAL_SPIN = 50             # degrees per second
ARRIVE_SECONDS = 1.1         # arrive(): the portal flares, she pops out and lands, the portal closes
EMERGE = (0.2, 0.65)         # ...she comes out over this part of it (seconds)

MOTE = 1                     # vanish(): squares this many sprite pixels wide
VANISH_SWEEP = 1.0           # seconds for the dissolving to climb from her feet to her head
MOTE_LIFE = 0.9              # seconds each mote drifts and fades
DREAM = QColor("#A8F0FF")    # what the motes glow toward as they fade

EMOTE_SECONDS = 1.8
INK = "#3B3049"

def _glyph(text, color, size=1.0, font="Segoe UI Symbol"):
    def draw(painter, cx, cy, r, now):
        painter.setPen(QColor(color))
        painter.setFont(QFont(font, max(6, int(r * 0.95 * size)), QFont.Bold))
        painter.drawText(QRectF(cx - r, cy - r, 2 * r, 2 * r), Qt.AlignCenter, text)
    return draw

def _sweat(painter, cx, cy, r, now):
    drop = QPainterPath()
    drop.moveTo(cx, cy - r * 0.65)
    drop.cubicTo(cx + r * 0.6, cy + r * 0.1, cx + r * 0.45, cy + r * 0.6, cx, cy + r * 0.6)
    drop.cubicTo(cx - r * 0.45, cy + r * 0.6, cx - r * 0.6, cy + r * 0.1, cx, cy - r * 0.65)
    painter.setPen(QPen(QColor("#2E6FB0"), 1.5))
    painter.setBrush(QColor("#7FC3F0"))
    painter.drawPath(drop)

def _anger(painter, cx, cy, r, now):
    painter.setPen(QPen(QColor("#D23C3C"), max(2.0, r * 0.18), Qt.SolidLine, Qt.RoundCap))
    painter.setBrush(Qt.NoBrush)
    g, s = r * 0.18, r * 0.5
    for fx, fy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):  # four little bulging corners
        corner = QPainterPath()
        corner.moveTo(cx + fx * g, cy + fy * s)
        corner.quadTo(cx + fx * g, cy + fy * g, cx + fx * s, cy + fy * g)
        painter.drawPath(corner)

def _think(painter, cx, cy, r, now):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#8A8296"))
    shown = int(now * 3) % 4  # 0 to 3 dots, over and over
    for i in range(shown):
        painter.drawEllipse(QPointF(cx + (i - 1) * r * 0.55, cy + r * 0.1), r * 0.16, r * 0.16)

def _dizzy(painter, cx, cy, r, now):
    painter.save()
    painter.translate(cx, cy)
    painter.rotate(now * 360 % 360)
    _glyph("✦", "#E8B04B")(painter, 0, 0, r, now)
    painter.restore()

EMOTES = {
    "heart": _glyph("♥", "#E0507A"), "exclaim": _glyph("!", "#E07A1F", font="Segoe UI"),
    "question": _glyph("?", "#7A5BC8", font="Segoe UI"), "note": _glyph("♪", "#C8902E"),
    "zzz": _glyph("z", "#4A7FC8", 0.85, font="Segoe UI"), "sparkle": _glyph("✦", "#E8B04B"),
    "sweat": _sweat, "anger": _anger, "think": _think, "dizzy": _dizzy,
}

class Body(QWidget):
    clicked = Signal()               # left click (without dragging)
    menu_requested = Signal(QPoint)  # right click, at this screen position
    moved = Signal()                 # she moved (the bubble follows her)
    vanished = Signal()              # vanish() has finished: she's gone
    met = Signal()                   # meet() has finished: she's at the spot, facing the way she was asked

    def __init__(self, sprites, portal=None, outfit="default", idle_animations=()):
        """sprites = her sprites/ folder (with default/ and optional outfit subfolders, or flat <mood>.pngs).
        portal = shown instead of her until arrive() (None: here at once)."""
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(W, H)
        self.sprite_root = sprites
        self.idle_animations = list(idle_animations)
        self.outfit = outfit or "default"
        self.sprite_dir = sprites
        self.sprites = {}
        self.idle_sprites = {}
        self._load_outfit(self.outfit)
        self.mood = "neutral"
        self.held = False            # True while she's talking or you're typing: no wandering

        floor = self._screen().bottom()
        self.foot_x = float(self._screen().left() + self._screen().width() * random.uniform(0.6, 0.85))
        self.foot_y = float(floor)   # her feet, in screen coordinates (QWidget already has x/y)
        self.vy = 0.0
        self.mode = "idle"           # idle, walk, drag or fall
        self.facing = 1              # 1 = walking right, -1 = left
        self.face = None             # while standing: 1 = right, -1 = left, None = as drawn
        self.staying = False         # meet(): she stays put (no wandering) until part()
        self.meet_face = None        # meet(): the way she'll face once there
        self.target = self.foot_x
        self.phase = 0.0             # walk cycle: each whole number is one hop
        self.idle_until = time.time() + random.uniform(*IDLE_SECONDS)
        self.pulse_at = -10.0        # when the last squish started
        self.pulse_size = 0.0
        self.drag_from = None
        self.move_name, self.move_at = None, 0.0    # the one-off move playing (see moves.PRESETS)
        self.idle_anim, self.idle_anim_at = None, 0.0  # the idle animation playing (see [[idle_animations]])
        self.idle_anim_until, self.idle_anim_emote_at = 0.0, 0.0
        self.emote_name, self.emote_at = None, 0.0  # the emote icon showing
        self.thinking = False                       # shows a "…" thought icon while the model writes
        self.portal = self._load(portal) if portal and os.path.exists(portal) else None
        self.state = "portal" if self.portal else "here"  # portal -> arriving (arrive()) -> here
        self.portal_at = time.time()                # when the portal opened, or she started arriving
        self.landed = self.portal is None           # she's dropped out of the portal onto the floor
        self.motes, self.vanish_at = [], 0.0        # vanish(): the pieces of her, and when she started going
        self.keep_clear = lambda: []                # spots she doesn't wander onto (the others')

        self.last = time.time()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)
        self._place()

    # --- things the app calls ---

    def _load_outfit(self, outfit):
        """Load sprites for `outfit` from sprites/<outfit>/ (falling back to default/ for missing moods, e.g.
        story_moods). Idle sprites are only loaded if present in the active outfit (optional)."""
        default_dir = os.path.join(self.sprite_root, "default")
        idle_names = {a["sprite"] for a in self.idle_animations}
        if os.path.isdir(default_dir):
            wanted = os.path.join(self.sprite_root, outfit or "default")
            active_dir = wanted if os.path.isdir(wanted) else default_dir
            self.outfit = os.path.basename(active_dir)
            self.sprite_dir = active_dir
            default_pngs = self._load_dir(default_dir)
            active_pngs = default_pngs if active_dir == default_dir else self._load_dir(active_dir)
            self.sprites = {k: v for k, v in default_pngs.items() if k not in idle_names}
            self.sprites.update({k: v for k, v in active_pngs.items() if k not in idle_names})
            self.idle_sprites = {k: active_pngs[k] for k in idle_names if k in active_pngs}
        else:
            self.outfit = "default"
            self.sprite_dir = self.sprite_root
            all_pngs = self._load_dir(self.sprite_root)
            self.sprites = {k: v for k, v in all_pngs.items() if k not in idle_names}
            self.idle_sprites = {k: all_pngs[k] for k in idle_names if k in all_pngs}

    def _load_dir(self, folder):
        return {name[:-4]: self._load(os.path.join(folder, name))
                for name in os.listdir(folder) if name.endswith(".png")}

    def set_outfit(self, outfit):
        """Switch to another outfit subfolder (or 'default')."""
        self._load_outfit(outfit)
        if self.idle_anim and self.idle_anim["sprite"] not in self.idle_sprites:
            self.stop_idle_anim()
        self.update()

    def _eligible_idle_anims(self):
        return [a for a in self.idle_animations
                if a["sprite"] in self.idle_sprites and (a["moods"] is None or self.mood in a["moods"])]

    def start_idle_anim(self, anim=None, now=None):
        """Begin a procedural idle animation (one PNG + motion from moves.py). Returns True if started."""
        now = time.time() if now is None else now
        if anim is None:
            eligible = self._eligible_idle_anims()
            if not eligible:
                return False
            anim = random.choices(eligible, weights=[a["weight"] for a in eligible], k=1)[0]
        elif anim["sprite"] not in self.idle_sprites:
            return False
        self.idle_anim = anim
        self.idle_anim_at = now
        self.idle_anim_until = now + random.uniform(*anim["duration"])
        self.idle_anim_emote_at = now
        if anim.get("emote") and not self.thinking:
            self.emote(anim["emote"])
        self.update()
        return True

    def stop_idle_anim(self):
        if self.idle_anim is not None:
            self.idle_anim = None
            self.update()

    def set_mood(self, mood):
        if mood in self.sprites:
            if mood != self.mood:
                self.stop_idle_anim()
            self.mood = mood
            self.update()

    def squish(self, size=1.0):
        """A quick squash-and-bounce, like a little jelly wobble (used while she talks)."""
        self.pulse_at, self.pulse_size = time.time(), size

    def play(self, name):
        """Play one of moves.PRESETS (hop, bow, shiver, bonk...)."""
        if name in moves.PRESETS:
            self.stop_idle_anim()
            self.move_name, self.move_at = name, time.time()

    def emote(self, name):
        """Pop up an emote icon beside her head: heart, exclaim, question, note, sweat, anger, zzz, sparkle, dizzy."""
        if name:
            self.emote_name, self.emote_at = name, time.time()

    def think(self, on):
        """Show (or stop showing) the "…" thought icon while the model is writing her reply."""
        if on and not self.thinking:
            self.emote_name, self.emote_at = "think", time.time()
        elif not on and self.emote_name == "think":
            self.emote_name = None
        self.thinking = on

    def head(self):
        """The screen point just above her head (where the speech bubble's tail points)."""
        return QPoint(int(self.foot_x), int(self.foot_y - SIZE - 4))

    def front(self):
        """The way she's facing on screen: 1 = right, -1 = left (as drawn = right)."""
        return -1 if self._flipped() else 1

    def _flipped(self):
        return self.facing < 0 if self.mode == "walk" else (self.face or 1) < 0

    @property
    def here(self):
        """She's out of the portal: she can be clicked, dragged, and wander."""
        return self.state == "here"

    def arrive(self):
        """Her mind is ready: she pops out of the portal, which closes behind her."""
        if self.state == "portal":
            self.state, self.portal_at = "arriving", time.time()

    def vanish(self):
        """She leaves the dream: her sprite breaks into motes that drift up and fade, then `vanished` fires."""
        if self.state == "vanishing":
            return
        image = self.sprites.get(self.mood, self.sprites["neutral"]).toImage()
        cell = MOTE * SCALE
        self.motes = []
        for y in range(0, image.height(), cell):
            for x in range(0, image.width(), cell):
                color = image.pixelColor(x + cell // 2, y + cell // 2)
                if color.alpha() == 0:
                    continue
                delay = (1 - y / image.height()) * VANISH_SWEEP + random.uniform(0, 0.25)  # feet go first
                drift = (random.uniform(-18, 18), -random.uniform(35, 80), random.uniform(0, 6.28))
                self.motes.append((x - SIZE / 2, y - SIZE, color, delay, drift))
        self.state, self.vanish_at, self.emote_name, self.thinking = "vanishing", time.time(), None, False
        self.mode, self.move_name, self.idle_anim = "idle", None, None

    def hold(self, held):
        self.held = held
        if held:
            self.stop_idle_anim()
        if held and self.mode == "walk" and self.meet_face is None:
            self.target = self.foot_x  # finish this hop, then stand still (unless she's on her way to meet someone)

    def meet(self, x, face):
        """Walk to x and face `face` (1 = right, -1 = left) to chat. She stays until part(); `met` fires on arrival."""
        self.stop_idle_anim()
        left, right = self._screen().left() + SIZE / 2, self._screen().right() - SIZE / 2
        self.target, self.meet_face, self.staying = max(left, min(right, x)), face, True
        if self.mode in ("idle", "walk"):
            self.facing = 1 if self.target >= self.foot_x else -1
            self.mode, self.phase = "walk", 0.0  # even if she's there already: one hop and she's met

    def part(self):
        """The chat is over: she faces as usual again and wanders off when she likes."""
        self.staying, self.meet_face, self.face = False, None, None
        self.idle_until = time.time() + random.uniform(*IDLE_SECONDS)

    # --- movement ---

    def _tick(self):
        now = time.time()
        dt, self.last = min(now - self.last, 0.05), now
        floor = self._screen().bottom()

        if self.state == "arriving" and not self.landed and now - self.portal_at >= EMERGE[1]:
            self.landed = True
            self.squish(1.3)
            self.emote("sparkle")
        if self.state == "arriving" and now - self.portal_at >= ARRIVE_SECONDS:
            self.state = "here"
            self.idle_until = now + random.uniform(*IDLE_SECONDS)
        if self.state == "vanishing" and now - self.vanish_at >= VANISH_SWEEP + 0.25 + MOTE_LIFE:
            self.state = "gone"
            self.vanished.emit()
        if self.state != "here":
            pass  # no wandering in the portal, nor once she's leaving
        elif self.mode == "idle" and self.idle_anim is not None:
            if self.held or self.staying or self.meet_face is not None or now >= self.idle_anim_until:
                self.stop_idle_anim()
                self.idle_until = now + random.uniform(*IDLE_SECONDS)
            elif (self.idle_anim.get("emote") and not self.thinking
                  and now - self.idle_anim_emote_at >= IDLE_EMOTE_EVERY):
                self.emote(self.idle_anim["emote"])
                self.idle_anim_emote_at = now
        elif self.mode == "idle" and self.meet_face is not None:  # on her way to meet someone (after a drag, too)
            self.facing = 1 if self.target >= self.foot_x else -1
            self.mode, self.phase = "walk", 0.0
        elif self.mode == "idle" and not self.held and not self.staying and now > self.idle_until:
            if self._eligible_idle_anims() and random.random() < IDLE_ANIM_CHANCE:
                self.start_idle_anim(now=now)
            else:
                self.target = self._wander_target()
                self.facing = 1 if self.target > self.foot_x else -1
                self.mode, self.phase = "walk", 0.0

        elif self.mode == "walk":
            self.phase += dt / STEP
            if abs(self.target - self.foot_x) > 1:
                self.foot_x += self.facing * min(WALK_SPEED * dt, abs(self.target - self.foot_x))
            elif self.phase % 1 < dt / STEP:  # arrived, and this hop just landed
                self.mode, self.phase = "idle", 0.0
                self.idle_until = now + random.uniform(*IDLE_SECONDS)
                self.squish(0.6)
                if self.meet_face is not None:  # she's where she was going to meet someone: face them
                    self.face, self.meet_face = self.meet_face, None
                    self.met.emit()

        elif self.mode == "fall":
            self.vy += GRAVITY * dt
            self.foot_y += self.vy * dt
            if self.foot_y >= floor:
                self.foot_y, self.vy, self.mode = floor, 0.0, "idle"
                self.idle_until = now + random.uniform(*IDLE_SECONDS)
                self.squish(1.3)

        if self.mode in ("idle", "walk"):
            self.foot_y = floor
        self._place()
        self.update()

    def _wander_target(self, tries=10):
        """Somewhere along the floor to wander to, not on top of anyone else (else where she is)."""
        left, right = self._screen().left() + SIZE / 2, self._screen().right() - SIZE / 2
        taken = self.keep_clear()
        for _ in range(tries):
            x = max(left, min(right, self.foot_x + random.choice([-1, 1]) * random.uniform(120, 420)))
            if all(abs(x - other) >= SIZE for other in taken):
                return x
        return self.foot_x

    def _place(self):
        pos = QPoint(int(self.foot_x - W / 2), int(self.foot_y - FEET))
        if pos != self.pos():
            self.move(pos)
            self.moved.emit()

    def _shape(self):
        """(stretch sideways, stretch upward, tilt in degrees, shift right, shift down) for this moment."""
        sx = sy = 1.0
        rot = dx = dy = 0.0
        if self.mode == "walk":
            t = self.phase % 1                          # 0 = landing, 0.5 = top of the hop
            dy = -HOP * math.sin(math.pi * t)
            c = math.cos(2 * math.pi * t)               # 1 when landing (squash), -1 in the air (stretch)
            sx, sy = 1 + SQUASH * c, 1 - SQUASH * c
        elif self.mode == "drag":
            sx, sy = 0.92, 1.1                          # dangling a little when held
        elif self.mode == "fall":
            sx, sy = 0.9, 1.12
        elif self.idle_anim is not None:
            sx, sy, rot, dx, dy = moves.idle_anim_shape(self.idle_anim["move"], time.time() - self.idle_anim_at)
        else:
            sx, sy, rot, dx, dy = moves.idle_shape(self.mood, time.time())

        if self.move_name:                              # a one-off move on top
            seconds, shape = moves.PRESETS[self.move_name]
            progress = (time.time() - self.move_at) / seconds
            if progress >= 1:
                self.move_name = None
            else:
                msx, msy, mrot, mdx, mdy = shape(progress)
                k = SCALE / 3                           # (moves are measured at 3x size)
                sx, sy, rot, dx, dy = sx * msx, sy * msy, rot + mrot, dx + mdx * k, dy + mdy * k

        age = time.time() - self.pulse_at               # a squish: squash, then a small bounce back
        if age < 0.6:
            p = self.pulse_size * math.exp(-6 * age) * math.cos(18 * age)
            sx, sy = sx * (1 + 0.12 * p), sy * (1 - 0.14 * p)
        return sx, sy, rot, dx, dy

    def paintEvent(self, _):
        with painting.painter(self, f"a body ({self.state}, mood {self.mood})") as painter:
            self._paint(painter)

    def _paint(self, painter):
        now = time.time()
        if self.state in ("vanishing", "gone"):
            self._draw_motes(painter, now)
            return
        if self.state != "here":
            self._draw_portal(painter, now)
        arrival = self._arrival(now)
        if arrival is None:  # still in the portal
            return
        sx, sy, rot, dx, dy = self._shape()
        asx, asy, ady = arrival
        sx, sy, dy = sx * asx, sy * asy, dy + ady
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)  # keep the pixel art crisp
        painter.save()
        painter.translate(W / 2 + dx, FEET + dy)                      # her feet are the anchor point
        painter.rotate(rot)
        painter.scale(sx * (-1 if self._flipped() else 1), sy)
        sprite = (self.idle_sprites.get(self.idle_anim["sprite"]) if self.idle_anim else None) \
            or self.sprites.get(self.mood) or self.sprites["neutral"]
        painter.drawPixmap(QPointF(-SIZE / 2, -SIZE), sprite)
        painter.restore()
        self._draw_emote(painter, dx, dy)

    # --- the portal she arrives through ---

    def _arrival(self, now):
        """(stretch sideways, stretch upward, shift down) while she comes out of the portal, or None before."""
        if self.state == "here":
            return 1.0, 1.0, 0.0
        if self.state == "portal":
            return None
        start, end = EMERGE
        e = (now - self.portal_at - start) / (end - start)
        if e <= 0:
            return None
        if e >= 1:
            return 1.0, 1.0, 0.0
        grow = 1 + 2.7 * (e - 1) ** 3 + 1.7 * (e - 1) ** 2  # ease out with a little overshoot
        return grow * (1 - 0.2 * (1 - e)), grow * (1 + 0.3 * (1 - e)), -SIZE * 0.45 * (1 - e) ** 2

    def _draw_portal(self, painter, now):
        """The portal swirls open, spins and breathes while she loads; when she arrives it flares and closes."""
        age = now - self.portal_at
        if self.state == "portal":
            t = min(1.0, age / PORTAL_OPEN)
            size, glow = (1 - (1 - t) ** 3) * (1 + 0.05 * math.sin(now * 3)), 0.0
        else:
            flare = math.sin(math.pi * min(1.0, age / 0.35))     # a bright swell as she comes through
            closing = max(0.0, (age - EMERGE[1]) / (ARRIVE_SECONDS - EMERGE[1]))
            size, glow = (1 + 0.25 * flare) * (1 - closing ** 2), flare
        if size <= 0.01:
            return
        painter.save()
        painter.setRenderHint(QPainter.SmoothPixmapTransform)    # it spins: smoothing reads better
        painter.translate(W / 2, FEET - SIZE / 2)
        painter.rotate(now * PORTAL_SPIN % 360)
        painter.scale(size, size)
        target = QRectF(-SIZE / 2, -SIZE / 2, SIZE, SIZE)
        painter.drawPixmap(target, self.portal, QRectF(self.portal.rect()))
        if glow > 0.05:                                          # brighten it by drawing it again, added on
            painter.setCompositionMode(QPainter.CompositionMode_Plus)
            painter.setOpacity(glow)
            painter.drawPixmap(target, self.portal, QRectF(self.portal.rect()))
        painter.restore()

    def _draw_motes(self, painter, now):
        """vanish(): each piece of her waits its turn, then drifts up, swaying, glowing paler as it fades."""
        cell, age = MOTE * SCALE, now - self.vanish_at
        painter.setPen(Qt.NoPen)
        for x, y, color, delay, (vx, vy, sway) in self.motes:
            t = age - delay
            if t >= MOTE_LIFE:
                continue
            if t <= 0:
                painter.setOpacity(1.0)
                painter.setBrush(color)
                painter.drawRect(QRectF(W / 2 + x, FEET + y, cell, cell))
                continue
            k = t / MOTE_LIFE
            glow = QColor(*(int(a + (b - a) * min(1.0, k * 2)) for a, b in
                            ((color.red(), DREAM.red()), (color.green(), DREAM.green()), (color.blue(), DREAM.blue()))))
            size = cell * (1 - 0.5 * k)
            px = W / 2 + x + vx * t + 4 * math.sin(sway + t * 6)
            py = FEET + y + vy * t - 30 * t * t                  # drifting up, a little faster as it goes
            painter.setOpacity(1 - k)
            painter.setBrush(glow)
            painter.drawRect(QRectF(px + (cell - size) / 2, py + (cell - size) / 2, size, size))
        painter.setOpacity(1.0)

    # --- emote icons ---

    def _draw_emote(self, painter, dx, dy):
        now = time.time()
        if not self.landed:  # (no icons over the portal)
            return
        if self.thinking:
            name, age = "think", now - self.emote_at if self.emote_name == "think" else 1.0
        elif self.emote_name and now - self.emote_at < EMOTE_SECONDS:
            name, age = self.emote_name, now - self.emote_at
        else:
            return
        pop = min(1.0, age / 0.12) * (1 + 0.25 * math.sin(math.pi * min(1.0, age / 0.3)))  # pops in, overshoots
        fade = 1.0 if name == "think" else max(0.0, min(1.0, (EMOTE_SECONDS - age) / 0.4))
        r = 11 * SCALE / 2 * pop                                   # badge radius
        cx = W / 2 + dx + SIZE * 0.34                              # beside her head, on the right
        cy = FEET + dy - SIZE * 0.86 - 6 * min(1.0, age / EMOTE_SECONDS)  # floats up a little
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(fade)
        painter.setPen(QPen(QColor(INK), 2))
        painter.setBrush(QColor("#FFFDF7"))
        painter.drawEllipse(QPointF(cx, cy), r, r)
        draw = EMOTES.get(name)
        if draw:
            draw(painter, cx, cy, r, now)
        painter.setOpacity(1.0)

    # --- the mouse: click to talk, right click for the menu, drag to move her ---

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.menu_requested.emit(e.globalPosition().toPoint())
        elif e.button() == Qt.LeftButton and self.here:  # (the portal can't be dragged or talked to)
            self.stop_idle_anim()
            self.drag_from = e.globalPosition()

    def mouseMoveEvent(self, e):
        if self.drag_from is None:
            return
        pos = e.globalPosition()
        if self.mode != "drag" and (pos - self.drag_from).manhattanLength() > 6:
            self.mode = "drag"
        if self.mode == "drag":
            self.foot_x, self.foot_y = pos.x(), pos.y() + SIZE * 0.35  # held by the shoulders, roughly
            self._place()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.drag_from is None:
            return
        self.drag_from = None
        if self.mode == "drag":
            self.mode, self.vy = "fall", 0.0
        else:
            self.clicked.emit()

    # --- helpers ---

    def _load(self, name):
        pixmap = QPixmap(os.path.join(self.sprite_dir, name))  # an absolute path (the portal's) is kept
        return pixmap.scaled(pixmap.width() * SCALE, pixmap.height() * SCALE,
                             Qt.IgnoreAspectRatio, Qt.FastTransformation)  # nearest neighbour: crisp pixels

    def _screen(self):
        """The usable area of the screen she's on (above the taskbar)."""
        screen = QGuiApplication.screenAt(QPoint(int(getattr(self, "foot_x", 0)), int(getattr(self, "foot_y", 0)) - 10))
        return (screen or QGuiApplication.primaryScreen()).availableGeometry()
