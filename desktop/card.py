"""A card she draws or mentions (Tally's tarot), in its own little window beside her, on the side she's facing.

When one of her *actions* draws a card ("*draws Coin, upright*", "*draws Storm, reversed*"), or she names one ("The
Sky card is showing": the first one in a reply, if she hasn't drawn any: app.mention), the card pops out face
down, flips over (it squeezes to nothing and stretches back as the other side), settles with a glint (a reversed card
lands upside down, with a wobble), stays a while, then fades. The pictures are her items/<card>.png, with
items/back.png for the back. A character without items/back.png has no card window.
"""
import math, os, re, time
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget
from desktop import painting
from desktop.body import SCALE, SIZE

BACK = "back"        # items/back.png: the back of every card
MARGIN = 14          # room around the card, so the pop and the wobble never clip
POP = 0.22           # seconds: the card pops out, face down
FACE_DOWN = 0.3      # ...and stays face down for a moment
FLIP = 0.38          # ...then turns over
GLINT = 0.4          # a bright flash once it's turned
HOLD = 8.0           # seconds it stays after turning
FADE = 0.5           # seconds to fade out
BESIDE = SIZE * 0.3  # how far from her middle the card's near edge is
LIFT = SIZE * 0.08   # how far above her middle the card's middle is

# a word in her action that draws a card ("draws", "drew", "pulls", "flips over", "turns over", "reveals")
DRAWS = r"(?i:\b(?:draws?|drew|drawing|pulls?|pulled|flips?(?:\s+over)?|flipped|turns?\s+over|turned\s+over|reveals?)\b)"
REVERSED = re.compile(r"\b(?:reversed|upside[- ]down|inverted)\b", re.I)

def parse_draw(action, names):
    """The card an *action* draws, as (name, reversed), or None.
    'draws Coin, upright' -> ('coin', False); 'shuffles and draws the Storm, reversed' -> ('storm', True).
    The card's name must be written as a name (Coin or COIN), so 'draws closer to the window' draws nothing."""
    names = sorted((n for n in names if n != BACK), key=len, reverse=True)
    if not names:
        return None
    spelled = "|".join(f"{re.escape(n.capitalize())}|{re.escape(n.upper())}" for n in names)
    match = re.search(rf"{DRAWS}.*?\b({spelled})\b", action)
    if not match:
        return None
    return match.group(1).lower(), bool(REVERSED.search(action[match.end():]))

def hide_draws(text, names):
    """Her words as someone beside her hears them in a duet: each *action* that draws a card becomes *draws a card*.
    The card window shows the user which card and which way up; the other one only knows a card was drawn (Ruby can't
    see it at all, so Tally can tell her the Room is safety when it landed reversed)."""
    return re.sub(r"\*([^*]+)\*", lambda m: "*draws a card*" if parse_draw(m.group(1), names) else m.group(), text)

UPSIDE_DOWN = r"(?:reversed|upside[- ]down|inverted)"
SENTENCE_START = re.compile(r"(?:^|[.!?…])[\s\"'“”‘’(]*$")  # what's before a word that starts a sentence

def parse_mention(text, names):
    """The first card she names without drawing it, as (name, reversed), or None.
    'The Sky card is showing' -> ('sky', False); 'Ugh, the Storm, reversed!' -> ('storm', True).
    "<name> card" always counts. Alone, it must be written as a name (Storm) where a plain word has no capital:
    not at the start of a sentence ('Room for one more?') and not shouted ('what a STORM')."""
    names = sorted((n for n in names if n != BACK), key=len, reverse=True)
    if not names:
        return None
    for match in re.finditer(rf"\b({'|'.join(map(re.escape, names))})\b", text, re.I):
        word, before, after = match.group(), text[:match.start()], text[match.end():]
        called_a_card = re.match(rf"\s+card\b|,?\s+(?:upright|{UPSIDE_DOWN})\b", after, re.I)
        # (Gemma stresses a name with asterisks, so "the *Window*!" comes in as an action that's only its name)
        alone = word == word.capitalize() and (text.strip() == word or not SENTENCE_START.search(before))
        if called_a_card or alone:
            turned = (re.match(rf"(?:\s+card)?,?\s+(?:is\s+)?{UPSIDE_DOWN}\b", after, re.I)
                      or re.search(rf"\b{UPSIDE_DOWN}\s+$", before, re.I))
            return word.lower(), bool(turned)
    return None

def _smooth(p):
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)

def _load(path):
    pixmap = QPixmap(path)
    return pixmap.scaled(pixmap.width() * SCALE, pixmap.height() * SCALE,
                         Qt.IgnoreAspectRatio, Qt.FastTransformation)  # nearest neighbour: crisp pixels

def has_cards(items):
    """Her items folder has a card back, so she gets a card window."""
    return os.path.isfile(os.path.join(items, BACK + ".png"))

class Card(QWidget):
    def __init__(self, items, body):
        """items = her items/ folder (<card>.png and back.png). body = her Body: the card stays beside it."""
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)  # clicks go through it
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.body = body
        pictures = {name[:-4].lower(): _load(os.path.join(items, name))
                    for name in os.listdir(items) if name.lower().endswith(".png")}
        self.back = pictures.pop(BACK)
        self.faces = pictures
        self.w, self.h = self.back.width(), self.back.height()
        side = max(self.w, self.h) + 2 * MARGIN  # square: a reversed card turns sideways on its way round
        self.setFixedSize(side, side)
        self.face, self.reversed, self.stay = None, False, False
        self.started, self.fading_at = 0.0, None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    @property
    def names(self):
        """The cards she can draw (their items/ file names, lowercase)."""
        return set(self.faces)

    def draw(self, name, reversed_=False, stay=False):
        """She draws this card: it pops out beside her and turns over. A card already showing is swapped for it.
        stay = true keeps it on screen without fading until release() or dismiss()."""
        if name not in self.faces:
            return
        self.face, self.reversed, self.stay = name, reversed_, stay
        self.started, self.fading_at = time.time(), None
        self.follow()
        self.show()
        self.raise_()
        self.timer.start(16)

    def release(self):
        """Let a staying card fade out on its normal schedule (or right away if it has already been up long enough)."""
        self.stay = False

    def dismiss(self):
        """Fade it out now (she's leaving)."""
        self.stay = False
        if self.isVisible() and self.fading_at is None:
            self.fading_at = time.time()

    def follow(self):
        """Stand beside her, on the side she's facing (the other side if that one is off the screen)."""
        body = self.body
        screen = body._screen()
        side = body.front()
        reach = BESIDE + self.w / 2
        cx = body.foot_x + side * reach
        if cx - self.w / 2 < screen.left() or cx + self.w / 2 > screen.right():
            cx = body.foot_x - side * reach
        cy = body.foot_y - SIZE / 2 - LIFT
        self.move(int(cx - self.width() / 2), int(cy - self.height() / 2))

    # --- the animation ---

    def _tick(self):
        now = time.time()
        if self.body.state in ("vanishing", "gone"):
            self.dismiss()
        if not self.stay and self.fading_at is None and now - self.started > POP + FACE_DOWN + FLIP + HOLD:
            self.fading_at = now
        if self.fading_at is not None and now - self.fading_at >= FADE:
            self.timer.stop()
            self.hide()
            return
        self.update()

    def _pose(self, now):
        """(picture, stretch sideways, size, tilt in degrees, shift up, glint 0-1) for this moment."""
        t = now - self.started
        turn_at = POP + FACE_DOWN
        if t < POP:                                     # pops out face down, a little overshoot
            p = t / POP
            size = 0.5 + 0.5 * p + 0.12 * math.sin(math.pi * p)
            return self.back, 1.0, size, 0.0, 10 * (1 - p), 0.0
        if t < turn_at:                                 # face down, a small bob
            p = (t - POP) / FACE_DOWN
            return self.back, 1.0, 1.0, 0.0, 2 * math.sin(math.pi * p), 0.0
        if t < turn_at + FLIP:                          # turns over: squeezes to nothing, stretches back as the face
            p = (t - turn_at) / FLIP
            picture = self.back if p < 0.5 else self.faces[self.face]
            tilt = 180 * _smooth((p - 0.5) / 0.5) if self.reversed and p >= 0.5 else 0.0
            return picture, abs(math.cos(math.pi * p)), 1.0 + 0.08 * math.sin(math.pi * p), tilt, \
                8 * math.sin(math.pi * p), 0.0
        a = t - turn_at - FLIP                          # turned: settles with a wobble (bigger if reversed)
        wobble = (9 if self.reversed else 4) * math.exp(-5 * a) * math.sin(16 * a)
        glint = math.sin(math.pi * a / GLINT) if a < GLINT else 0.0
        return self.faces[self.face], 1.0, 1.0, (180 if self.reversed else 0) + wobble, 0.0, glint

    def paintEvent(self, _):
        with painting.painter(self, f"a card ({self.face})") as painter:
            self._paint(painter)

    def _paint(self, painter):
        if self.face is None:
            return
        now = time.time()
        picture, stretch, size, tilt, up, glint = self._pose(now)
        fade = 1.0 if self.fading_at is None else max(0.0, 1 - (now - self.fading_at) / FADE)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)  # keep the pixel art crisp
        painter.setOpacity(fade)
        painter.translate(self.width() / 2, self.height() / 2 - up)
        painter.rotate(tilt)
        painter.scale(max(stretch, 0.001) * size, size)
        target = QRectF(-self.w / 2, -self.h / 2, self.w, self.h)
        painter.drawPixmap(target, picture, QRectF(picture.rect()))
        if glint > 0.02:                                # brighten it by drawing it again, added on
            painter.setCompositionMode(QPainter.CompositionMode_Plus)
            painter.setOpacity(fade * 0.55 * glint)
            painter.drawPixmap(target, picture, QRectF(picture.rect()))
