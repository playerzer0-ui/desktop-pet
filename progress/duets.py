"""Two characters on the desktop chatting with each other. Topics are in character/duets/<one>-<other>.toml.
Each one only sees her own conversation, so the other's line reaches her as a stage direction.
desktop/scene.py decides when a chat starts and plays the lines.
"""
import os, random, re, tomllib
from engine.config import HERE
from mind.directions import direction

DUET_DIR = os.path.join(HERE, "character", "duets")
CARD = re.compile(r"([A-Za-z]+)(?:, (upright|reversed))?")  # a topic's card = "Room, reversed"

def card(topic):
    """The card a topic has the starter draw, as (name, reversed) like ("room", True), or None."""
    match = CARD.fullmatch(topic.get("card", ""))
    return (match.group(1).lower(), match.group(2) == "reversed") if match else None

class Pair:
    def __init__(self, path):
        with open(path, "rb") as f:
            data = tomllib.load(f)
        self.folders = set(os.path.basename(path)[:-5].split("-", 1))
        self.every = tuple(data.get("every", (4, 10)))  # minutes of quiet before they chat
        self.lines = tuple(data.get("lines", (3, 4)))   # lines in a chat
        self.topics = data["topics"]
        for i, t in enumerate(self.topics, 1):
            missing = [key for key in ("stage", "starts", "about") if key not in t]
            if missing:
                raise ValueError(f"{path}: topic {i} is missing: {', '.join(missing)}")
            if t["starts"] not in self.folders:
                raise ValueError(f"{path}: topic {i} starts = {t['starts']!r}, which isn't one of {sorted(self.folders)}")
            if not 1 <= t["stage"] <= 5:
                raise ValueError(f"{path}: topic {i} stage must be 1-5")
            if "card" in t and not (isinstance(t["card"], str) and CARD.fullmatch(t["card"])):
                raise ValueError(f'{path}: topic {i} card = {t["card"]!r}: write it like "Room" or "Room, reversed"')
        if not (1 <= self.lines[0] <= self.lines[1]) or not (0 < self.every[0] <= self.every[1]):
            raise ValueError(f"{path}: lines and every are [low, high], above 0")
        self.recent = []

    def pick(self, stage, rng=random):
        """A topic open at this stage and not used lately, or None."""
        open_ = [t for t in self.topics if t["stage"] <= stage]
        fresh = [t for t in open_ if t["about"] not in self.recent] or open_
        if not fresh:
            return None
        topic = rng.choice(fresh)
        self.recent = (self.recent + [topic["about"]])[-max(1, len(open_) // 2):]
        return topic

    def gap(self, rng=random):
        """Seconds of quiet before the next chat."""
        return rng.uniform(*self.every) * 60

    def length(self, rng=random):
        return rng.randint(*self.lines)

def load(folders):
    """The pair's topics, or None if they have no duet file."""
    a, b = folders
    for name in (f"{a}-{b}.toml", f"{b}-{a}.toml"):
        path = os.path.join(DUET_DIR, name)
        if os.path.exists(path):
            return Pair(path)
    return None

def opener(speaker, listener, topic):
    them = listener.pronouns["them"]
    drawn = card(topic)
    # (only the card's name: told *draws Room, reversed* and to call it safety, Tally told Ruby it was reversed.
    #  The card window shows it the right way up: scene.duet_said)
    # (told "then draws no other card", Tally wrote it out: "*draws Harbor*, then draws no other card.")
    name = drawn[0].capitalize() if drawn else ""
    draws = f" The one card {{they}} draws for {listener.name} is the {name}: *draws {name}*." if drawn else ""
    return direction(speaker.fill(f"{{name}} turns to {listener.name} and starts a little chat with {them} about "
                                  f"{topic['about']}.{draws} {{They}} talks to {listener.name}, not to the user (who "
                                  f"can see and hear them both, and is \"you\" or \"the user\": never guess their "
                                  f"gender). " + TOGETHER.format(listener=listener.name) + _voice(speaker)))

def _voice(speaker):
    """Her in_duets note (character.toml), if she has one: how she sounds with a friend."""
    return speaker.fill(" " + speaker.in_duets) if speaker.in_duets else ""

# (told only "not about", Ruby still said "Opal's tea is so sweet! Her footsteps are light" with Opal beside her)
TOGETHER = ("{{They}} speaks straight to {listener}, not about {listener}: every sentence is said to {listener}'s face, "
            "the way friends talk, never a report about {listener} for someone else to hear. "
            # (Gemma still talked about Opal beside her: the shape of the sentence works where the rule didn't)
            # (shown "{listener}, you...", Gemma wrote "You are very bright, you!" every line)
            "{{They}} calls {listener} by name. They are both standing on the user's desktop, "
            "far from home: nothing from back home (an oven, a lamp, a plant) is here to touch.")

def reply(speaker, listener, heard, last=False):
    """The stage direction for answering what the listener just said."""
    text = speaker.fill(f'{listener.name} says to {{name}}: "{heard}" {{name}} answers {listener.name}, not the user, '
                        f"in {{their}} own new words, never repeating what {listener.name} just said. "
                        + TOGETHER.format(listener=listener.name) + _voice(speaker))
    if last:
        text += speaker.fill(" {They} wraps the little chat up.")
    return direction(text)
