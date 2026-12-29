"""A character, loaded from her folder (character/pip/). The code never names a character, so another one is
just another folder.

    pip = Character("pip")
    pip.staged("lore.md", 2)      a file from her folder, with only what she shares at trust stage 2
    pip.fill("{name} says something on {their} own")  ->  "Pip says something on her own"

An NPC lives in character/npc/<folder>/ (same files, no quests): she only ever comes when a story step's `needs`
names her, and keeps nothing between sittings (no trust, diary or memories). The cast's scans only look one
level deep, so they never find her: Character("opal") still loads her.
"""
import datetime, os, re, tomllib
from mind import events
from engine.config import HERE, LOG_DIR, SAVES_DIR

DEFAULT = "pip"  # who opens when no character is named
DEFAULT_OUTFIT = "default"  # sprites/<outfit>/
PORTAL = os.path.join(HERE, "character", "portal.png")  # shared by everyone

def _roots():
    """(folder holding characters, whether they're NPCs): the cast's, then the NPCs'."""
    return [(os.path.join(HERE, "character"), False), (os.path.join(HERE, "character", "npc"), True)]

def _everyone():
    """(folder, its directory, npc) for every character and NPC."""
    found = []
    for root, npc in _roots():
        if os.path.isdir(root):
            found += [(f, os.path.join(root, f), npc) for f in sorted(os.listdir(root))
                      if os.path.isfile(os.path.join(root, f, "character.toml"))]
    return found

def npcs():
    """The NPCs' folders (character/npc/)."""
    return [folder for folder, _, npc in _everyone() if npc]

def cast():
    """Every character's names (NPCs too): the name they go by and their folder (Vesper / Mira)."""
    names = set()
    for folder, where, _ in _everyone():
        with open(os.path.join(where, "character.toml"), "rb") as f:
            names |= {tomllib.load(f)["name"], folder.capitalize()}
    return names

class Character:
    def __init__(self, folder=DEFAULT):
        self.folder = folder
        self.npc = not is_character(folder) and is_npc(folder)
        self.dir = os.path.join(HERE, "character", *(["npc"] if self.npc else []), folder)
        with open(os.path.join(self.dir, "character.toml"), "rb") as f:
            c = tomllib.load(f)
        if self.npc and ("quests" in c or "major_quests" in c):
            raise ValueError("an NPC (character/npc/) has no quests: she keeps nothing between sittings")
        self.name = c["name"]
        self.pronouns = dict(zip(("they", "them", "their"), c["pronouns"]))
        self.about = c["about"]
        self.moods = set(c["moods"])
        self.story_moods = set(c.get("story_moods", []))  # only a story step sets these, like injured
        self.stage_names = {i + 1: name for i, name in enumerate(c["stage_names"])}
        self.examples = [(e["user"], e["reply"]) for e in c["examples"]]
        self.idle_topics = [(int(stage), topic) for stage, topics in c["idle_topics"].items() for topic in topics]
        self.idle_note = c["idle_note"]  # required, so a key misplaced under a [table] fails loudly
        self.daily_minutes = c.get("daily_minutes")  # None = no limit
        if self.daily_minutes is not None and (not isinstance(self.daily_minutes, int) or self.daily_minutes <= 0):
            raise ValueError("daily_minutes must be a whole number of minutes above 0 (or left out for no limit)")
        needed = self.daily_minutes is not None
        self.time_warning = _by_stage(c, "time_warning", needed)
        self.time_up = _by_stage(c, "time_up", needed)
        # the stage she shows while her friend is on the desktop, so her secrets can't slip out
        self.with_friend_stage = c.get("with_friend_stage")
        if self.with_friend_stage is not None and self.with_friend_stage not in (1, 2, 3, 4, 5):
            raise ValueError("with_friend_stage must be a trust stage, 1-5 (or left out: no mask)")
        quests = c.get("quests", {}) if self.npc else c["quests"]
        self.quests = [(quest_id, int(stage), about) for stage, asks in quests.items() for quest_id, about in asks.items()]
        # the card she draws whenever she arrives, and what each means: {"Storm": [upright, reversed], "Window": [one]}
        self.arrival_card, self.cards = c.get("arrival_card"), c.get("cards", {})
        if not all(isinstance(m, list) and len(m) in (1, 2) and all(isinstance(t, str) and t for t in m)
                   for m in self.cards.values()):
            raise ValueError('each card in [cards] needs its meanings, like Storm = ["upright", "reversed"] (or one)')
        if self.arrival_card is not None and not (isinstance(self.arrival_card, str) and len(self.cards) > 1
                                                  and "{card}" in self.arrival_card):
            raise ValueError("arrival_card must be text with {card} in it, and needs at least two cards in [cards]")
        self.major_quests = _major_quests(c.get("major_quests", {}), self.moods | self.story_moods, folder, self.cards)
        # text the model is stopped from writing in her replies at all (Tally's "…": told not to, Gemma did anyway)
        self.never_writes = c.get("never_writes", [])
        if not isinstance(self.never_writes, list) or not all(isinstance(t, str) and t for t in self.never_writes):
            raise ValueError('never_writes must be a list of text, like ["…", "..."] (or left out)')
        self.first_visit = c.get("first_visit")  # what her very first greeting is about
        # how she sounds chatting with another character (duets.py): added to each of her lines' cues
        self.in_duets = c.get("in_duets")
        if self.in_duets is not None and not (isinstance(self.in_duets, str) and self.in_duets.strip()):
            raise ValueError("in_duets must be text (how she sounds chatting with a friend), or left out")
        # her goodbye when the one she came with goes home first and she follows (an NPC: Opal after Ruby)
        self.left_behind = c.get("left_behind")
        if self.left_behind is not None and not isinstance(self.left_behind, str):
            raise ValueError("left_behind must be text (how her goodbye goes when the one she came with left first)")
        self.sprites = os.path.join(self.dir, "sprites")
        self.idle_animations = _idle_animations(c.get("idle_animations", []), self.moods | self.story_moods)
        self.outfit_days = _outfit_days(c.get("outfit_days", {}))
        self.outfit_info = _outfit_info(c.get("outfits", {}))
        self.outfit_descriptions = {name: info["wear"] for name, info in self.outfit_info.items()}
        self.items = os.path.join(self.dir, "items")  # optional: cards she draws (desktop/card.py)
        self.portal = PORTAL
        # (an NPC's save only lasts a sitting: Session starts it fresh every time)
        self.save_path = os.path.join(SAVES_DIR, *(["npc"] if self.npc else []), folder + ".json")
        self.log_path = os.path.join(LOG_DIR, folder + ".log")
        self.events = events.parse(self.text("events.md"))

    @staticmethod
    def at_stage(lines, stage):
        """From {stage: line}, the line for this stage: the highest at or below it."""
        return lines[max(s for s in lines if s <= stage)]

    @property
    def gates(self):
        """Stage -> the quest id that opens the next stage."""
        return {stage: "major-" + q["id"] for stage, q in self.major_quests.items()}

    def text(self, name):
        with open(os.path.join(self.dir, name), encoding="utf-8") as f:
            return f.read()

    def staged(self, name, stage, today=None):
        """A file with only what she shares at this stage, and only the dated lines true today."""
        return for_stage(before_stage(on_date(self.text(name), today), stage), stage)

    def fill(self, text):
        """Fill {name}, {they}, {them}, {their} (and {They}...) in a prompt."""
        for key, word in self.pronouns.items():
            text = text.replace("{" + key + "}", word).replace("{" + key.capitalize() + "}", word.capitalize())
        return text.replace("{name}", self.name)

    def outfit_dir(self, outfit=DEFAULT_OUTFIT):
        """The folder for one outfit's sprites (character/<folder>/sprites/<outfit>/)."""
        return os.path.join(self.sprites, outfit or DEFAULT_OUTFIT)

    def outfits(self):
        """Every outfit subfolder inside sprites/ (sorted, default first if present)."""
        if not os.path.isdir(self.sprites):
            return []
        found = [name for name in sorted(os.listdir(self.sprites))
                 if os.path.isdir(os.path.join(self.sprites, name)) and not name.startswith((".", "__"))]
        if DEFAULT_OUTFIT in found:
            found.remove(DEFAULT_OUTFIT)
            found.insert(0, DEFAULT_OUTFIT)
        return found

RETIRES = re.compile(r"\[until stage ([1-5])\]\s*")

def before_stage(text, stage):
    """Drop lines a later stage replaces, like:  - [until stage 4] Someone pays her, and she won't say who"""
    kept = []
    for line in text.splitlines():
        mark = RETIRES.search(line)
        if mark and stage >= int(mark.group(1)):
            continue
        kept.append(RETIRES.sub("", line))
    return "\n".join(kept)

DATED = re.compile(r"\[(until|from) (\d{4}-\d\d-\d\d)\]\s*")

def on_date(text, today=None):
    """Keep only the dated lines true today, like:  - [until 2026-11-20] the library is still standing
    (the model doesn't work it out from the date itself)."""
    today = (today or datetime.date.today()).isoformat()
    kept = []
    for line in text.splitlines():
        mark = DATED.search(line)
        if mark:
            when, day = mark.groups()
            if (today < day) != (when == "until"):
                continue
            line = DATED.sub("", line, count=1)
        kept.append(line)
    return "\n".join(kept)

def for_stage(text, stage):
    """Keep the '# Stage N' blocks up to this stage, merging sections with the same heading so the model reads
    each topic once. Lines before the first block are always kept."""
    preamble = []
    tree = {"lines": [], "children": {}}
    block = None  # stage of the block we're in
    path = []     # headings we're inside
    for line in text.splitlines():
        if not line.strip():
            continue
        stage_heading = re.match(r"# Stage ([1-5])\s*$", line)
        if stage_heading:
            block, path = int(stage_heading.group(1)), []
        elif block is None:
            preamble.append(line)
        elif block <= stage:
            heading = re.match(r"(#{2,}) (.*)", line)
            if heading:
                depth = len(heading.group(1)) - 2  # '##' = top level
                path = path[:depth] + [heading.group(2).strip()]
                continue
            section = tree
            for name in path:
                section = section["children"].setdefault(name, {"lines": [], "children": {}})
            section["lines"].append(line)

    parts = ["\n".join(preamble)] if preamble else []
    def write(section, level):
        for name, child in section["children"].items():
            parts.append("\n".join(["#" * level + " " + name] + child["lines"]))
            write(child, level + 1)
    write(tree, 2)
    return "\n\n".join(parts)

def _by_stage(toml, key, required):
    """A [key] table of lines by the stage they start at, like [time_warning]: {1: "...", 3: "..."}."""
    table = {int(stage): line for stage, line in toml.get(key, {}).items()}
    if any(not 1 <= stage <= 5 for stage in table):
        raise ValueError(f"[{key}]: stages are 1-5")
    if required and 1 not in table:
        raise ValueError(f"[{key}] needs a line for stage 1 (they have a daily_minutes limit)")
    return table

def _idle_animations(entries, moods):
    """[[idle_animations]] in character.toml, checked and normalized."""
    if not isinstance(entries, list):
        raise ValueError("idle_animations must be a list of [[idle_animations]] tables")
    found = []
    for i, raw in enumerate(entries, 1):
        where = f"[[idle_animations]] {i}"
        if not isinstance(raw, dict):
            raise ValueError(f"{where} must be a table")
        sprite = raw.get("sprite")
        if not isinstance(sprite, str) or not sprite.strip():
            raise ValueError(f"{where} is missing: sprite (the PNG name, like \"idle1\")")
        sprite = sprite.strip()
        if sprite in moods:
            raise ValueError(f"{where}: sprite {sprite!r} is already one of the character's moods")
        move = raw.get("move", "still")
        if not isinstance(move, str) or not move.strip():
            raise ValueError(f"{where}: move must be text (an animation name in moves.py)")
        emote = raw.get("emote")
        if emote is not None and (not isinstance(emote, str) or not emote.strip()):
            raise ValueError(f"{where}: emote must be text (an emote name) or left out")
        dur = raw.get("duration", [6.0, 12.0])
        if isinstance(dur, (int, float)) and not isinstance(dur, bool) and dur > 0:
            duration = (float(dur), float(dur))
        elif (isinstance(dur, list) and len(dur) == 2
              and all(isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 for x in dur)
              and dur[0] <= dur[1]):
            duration = (float(dur[0]), float(dur[1]))
        else:
            raise ValueError(f"{where}: duration must be a positive number or [min, max] seconds")
        allowed_moods = raw.get("moods")
        if allowed_moods is not None:
            if not isinstance(allowed_moods, list) or not all(isinstance(m, str) for m in allowed_moods):
                raise ValueError(f"{where}: moods must be a list of mood names")
            bad = [m for m in allowed_moods if m not in moods]
            if bad:
                raise ValueError(f"{where}: moods has {', '.join(bad)}, which aren't in this character's moods")
            allowed_moods = set(allowed_moods)
        weight = raw.get("weight", 1.0)
        if not isinstance(weight, (int, float)) or isinstance(weight, bool) or weight <= 0:
            raise ValueError(f"{where}: weight must be a number above 0")
        found.append({
            "sprite": sprite,
            "move": move.strip(),
            "emote": emote.strip() if emote else None,
            "duration": duration,
            "moods": allowed_moods,
            "weight": float(weight),
        })
    return found

_WEEKDAYS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}

def _parse_weekdays(key):
    """'monday' -> [0], 'tuesday-thursday' -> [1, 2, 3], 'weekday' -> [0..4], 'weekend' -> [5, 6]."""
    k = key.strip().lower()
    if k in ("weekday", "weekdays"):
        return [0, 1, 2, 3, 4]
    if k in ("weekend", "weekends"):
        return [5, 6]
    if k in _WEEKDAYS:
        return [_WEEKDAYS[k]]
    if "-" in k:
        left, right = (part.strip() for part in k.split("-", 1))
        if left in _WEEKDAYS and right in _WEEKDAYS:
            start, end = _WEEKDAYS[left], _WEEKDAYS[right]
            days = [start]
            while days[-1] != end:
                days.append((days[-1] + 1) % 7)
            return days
    raise ValueError(f"[outfit_days]: unknown day or range {key!r} (use monday..sunday, tue-thu, weekday, weekend)")

def _outfit_days(table):
    """[outfit_days] in character.toml -> {weekday (0=Mon..6=Sun): outfit}."""
    if not isinstance(table, dict):
        raise ValueError("[outfit_days] must be a table, like monday = \"default\"")
    by_day = {}
    for key, value in table.items():
        days = _parse_weekdays(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"[outfit_days].{key}: must be an outfit name (text)")
        name = value.strip()
        for d in days:
            by_day[d] = name
    return by_day

def _outfit_info(table):
    """[outfits] in character.toml -> {outfit: {"wear": str, "greeting": str | None, "vibe": str | None}}.
    Each entry can be a plain description string or a [outfits.<name>] table with wear (required), greeting, vibe."""
    if not isinstance(table, dict):
        raise ValueError('[outfits] must be a table, like casual = "a purple dress with no hat"')
    found = {}
    for name, raw in table.items():
        key = name.strip()
        if isinstance(raw, str) and raw.strip():
            found[key] = {"wear": raw.strip(), "greeting": None, "vibe": None, "no_arrival_card": False}
        elif isinstance(raw, dict):
            extra = set(raw) - {"wear", "greeting", "vibe", "no_arrival_card"}
            if extra:
                raise ValueError(f"[outfits.{key}] has unknown field(s): {', '.join(sorted(extra))} "
                                 "(use wear, greeting, vibe, no_arrival_card)")
            wear = raw.get("wear")
            if not isinstance(wear, str) or not wear.strip():
                raise ValueError(f"[outfits.{key}] is missing: wear (text describing the outfit)")
            no_card = raw.get("no_arrival_card", False)
            if not isinstance(no_card, bool):
                raise ValueError(f"[outfits.{key}].no_arrival_card must be true or false")
            entry = {"wear": wear.strip(), "greeting": None, "vibe": None, "no_arrival_card": no_card}
            g = raw.get("greeting")
            if g is not None:
                if isinstance(g, str) and g.strip():
                    entry["greeting"] = [g.strip()]
                elif isinstance(g, list) and g and all(isinstance(x, str) and x.strip() for x in g):
                    entry["greeting"] = [x.strip() for x in g]
                else:
                    raise ValueError(f"[outfits.{key}].greeting must be non-empty text or a list of texts")
            v = raw.get("vibe")
            if v is not None:
                if not isinstance(v, str) or not v.strip():
                    raise ValueError(f"[outfits.{key}].vibe must be non-empty text")
                entry["vibe"] = v.strip()
            found[key] = entry
        else:
            raise ValueError(f"[outfits].{key}: must be text describing the outfit, or a [outfits.{key}] table")
    return found

CARD = re.compile(r"([A-Za-z]+)(?:, (upright|reversed))?")  # a step's force_card = "Sky" or "Sky, reversed"

def parse_card(text):
    """Parse a card string like 'Sky' or 'Sky, reversed' -> ('sky', True), or None."""
    match = CARD.fullmatch(text) if isinstance(text, str) else None
    return (match.group(1).lower(), match.group(2) == "reversed") if match else None

def _major_quests(tables, moods, folder=None, cards=()):
    """[major_quests.N], checked: one moment (starts, done_when) or a story in steps."""
    found = {}
    for stage, q in tables.items():
        where = f"[major_quests.{stage}]"
        if not stage.isdigit() or not 1 <= int(stage) <= 4:
            raise ValueError(f"{where}: a major quest opens the next stage, so it belongs to stage 1-4")
        needed = ("id", "memory", "points", "steps") if "steps" in q else ("id", "starts", "done_when", "memory", "points")
        missing = [key for key in needed if key not in q]
        if missing:
            raise ValueError(f"{where} is missing: {', '.join(missing)}")
        if not isinstance(q.setdefault("needs_nice", True), bool):
            raise ValueError(f"{where} needs_nice must be true or false")
        if not isinstance(q.setdefault("private", False), bool):
            raise ValueError(f"{where} private must be true or false (only raised, and remembered, when it's just you)")
        if not isinstance(q.setdefault("note", ""), str):
            raise ValueError(f"{where} note must be text (a hidden note on each message she judges for it)")
        if not isinstance(q.setdefault("answer_words", ""), str):
            raise ValueError(f"{where} answer_words must be text (a pattern a real answer has to contain)")
        try:
            re.compile(q["answer_words"])
        except re.error as e:
            raise ValueError(f"{where} answer_words isn't a valid pattern: {e}")
        for i, step in enumerate(q.get("steps", []), 1):
            _check_step(f"{where} step {i}", step, moods, folder, cards)
        if "steps" in q and not q["steps"]:
            raise ValueError(f"{where} has no steps")
        found[int(stage)] = q
    return found

def is_character(folder):
    """A character in the cast (character/<folder>/), not an NPC."""
    return isinstance(folder, str) and os.path.isfile(os.path.join(HERE, "character", folder, "character.toml"))

def is_npc(folder):
    """An NPC (character/npc/<folder>/)."""
    return isinstance(folder, str) and os.path.isfile(os.path.join(HERE, "character", "npc", folder, "character.toml"))

_FOLDERS = {}  # character name -> folder ("Vesper" -> "mira"), cached so mid-stream lookups don't re-read disk

def folder_of(name):
    """The folder of the character (or NPC) who goes by this name ("Vesper" -> "mira"), or None."""
    if name in _FOLDERS:
        return _FOLDERS[name]
    for folder, where, _ in _everyone():
        with open(os.path.join(where, "character.toml"), "rb") as f:
            _FOLDERS[tomllib.load(f)["name"]] = folder
    return _FOLDERS.get(name)

def _check_step(where, step, moods, folder=None, cards=()):
    """One story step, checked, with its defaults filled in."""
    if "opens" not in step:
        raise ValueError(f"{where} is missing: opens")
    step.setdefault("leaves", False)
    step.setdefault("away_days", 0)
    step.setdefault("no_time_limit", False)
    if not isinstance(step.setdefault("card_stays", False), bool):
        raise ValueError(f"{where}: card_stays must be true or false (keeps the forced card on screen without fading)")
    if "force_card" in step:
        parsed = parse_card(step["force_card"])
        if not parsed:
            raise ValueError(f'{where}: force_card = {step["force_card"]!r}: write it like "Sky" or "Sky, reversed"')
        if cards and parsed[0] not in {c.lower() for c in cards}:
            raise ValueError(f"{where}: force_card {step['force_card']!r} isn't one of the character's cards ([cards])")
    if step.setdefault("ends", "after_it") not in ("after_it", "goodbyes", "duet", "answer", "day", "messages"):
        raise ValueError(f'{where}: ends must be "after_it", "goodbyes", "duet", "answer", "day" or "messages"')
    if not isinstance(step.setdefault("silent", False), bool):
        raise ValueError(f"{where}: silent must be true or false (no greeting, and she never speaks up on her own)")
    if step["silent"] and step["ends"] in ("after_it", "duet"):
        raise ValueError(f'{where}: a silent step says nothing when it begins, so it can\'t end "after_it" or with '
                         'a duet (try "messages", "answer" or "day")')
    if step["ends"] == "messages":
        missing = [key for key in ("messages", "breaks") if key not in step]
        if missing:
            raise ValueError(f"{where} ends with messages, so it needs: {', '.join(missing)}")
        if not isinstance(step["messages"], int) or step["messages"] < 1:
            raise ValueError(f"{where}: messages must be a whole number above 0")
        if not isinstance(step.setdefault("breaks_tokens", 600), int) or step["breaks_tokens"] < 50:
            raise ValueError(f"{where}: breaks_tokens must be a whole number, 50 or more (how long her breaking reply may run)")
        if "breaks_mood" in step and step["breaks_mood"] not in moods:
            raise ValueError(f"{where}: breaks_mood {step['breaks_mood']!r} isn't one of the character's moods")
    if not isinstance(step.setdefault("completes", False), bool):
        raise ValueError(f"{where}: completes must be true or false (the quest is done when this step ends)")
    _check_who(where, step, folder)
    if step["ends"] == "answer" and "done_when" not in step:
        raise ValueError(f"{where} ends with an answer, so it needs: done_when")
    if not isinstance(step.setdefault("answer_words", ""), str):
        raise ValueError(f"{where}: answer_words must be text (a pattern a real answer has to contain)")
    try:
        re.compile(step["answer_words"])
    except re.error as e:
        raise ValueError(f"{where}: answer_words isn't a valid pattern: {e}")
    step.setdefault("needs_nice", False)
    if not isinstance(step.setdefault("lingers", 0), int) or step["lingers"] < 0:
        raise ValueError(f"{where}: lingers must be a whole number of days, 0 or more")
    if "lingers_mood" in step and step["lingers_mood"] not in moods:
        raise ValueError(f"{where}: lingers_mood {step['lingers_mood']!r} isn't one of the character's moods")
    if step["lingers"] and "mood" not in step and "lingers_mood" not in step:
        raise ValueError(f"{where}: lingers keeps a mood for days after it, so it needs mood or lingers_mood")
    if step["ends"] == "goodbyes":
        missing = [key for key in ("goodbyes", "begs", "leaves_line") if key not in step]
        if missing:
            raise ValueError(f"{where} ends with goodbyes, so it needs: {', '.join(missing)}")
        if not isinstance(step["goodbyes"], int) or step["goodbyes"] < 1:
            raise ValueError(f"{where}: goodbyes must be a whole number above 0")
    if "mood" in step and step["mood"] not in moods:
        raise ValueError(f"{where}: mood {step['mood']!r} isn't one of the character's moods")
    if not isinstance(step["away_days"], int) or step["away_days"] < 0:
        raise ValueError(f"{where}: away_days must be a whole number, 0 or more")

def _check_who(where, step, folder=None):
    """Who has to be on the desktop for a step: needs, told_by or day (one of them, or none)."""
    said = [key for key in ("needs", "told_by", "day") if key in step]
    if len(said) > 1:
        raise ValueError(f"{where}: use one of needs, told_by and day, not {' and '.join(said)}")
    if "day" in step and step["day"] not in ("together", "alone", "away"):
        raise ValueError(f'{where}: day must be "together", "alone" or "away"')
    needs = step.get("needs")
    if needs is not None:
        if not isinstance(needs, list) or not needs or len(set(needs)) != len(needs):
            raise ValueError(f"{where}: needs must be a list of different folders")
        for f in needs:
            if not is_character(f) and not is_npc(f):
                raise ValueError(f"{where}: needs {f!r}, which isn't a character in character/ or character/npc/")
        if needs and is_npc(needs[0]):
            raise ValueError(f"{where}: needs {needs[0]!r} first, but the first one leads, and an NPC can't")
        if folder and folder not in needs:
            raise ValueError(f"{where}: needs must include {folder!r} herself (a step she's away for: told_by)")
    if "told_by" in step:
        if not is_character(step["told_by"]) or step["told_by"] == folder:
            raise ValueError(f"{where}: told_by must be another character's folder in character/")
    told = "told_by" in step or step.get("day") == "away"
    if told and step["ends"] != "after_it":
        raise ValueError(f"{where}: a step told for her while she's away (told_by, or day = \"away\") is told "
                         'in a greeting, so it ends "after_it"')
    if step["ends"] == "duet":
        duet = step.get("duet", {})
        if not {"starts", "about"} <= set(duet):
            raise ValueError(f'{where} ends with a duet, so it needs: duet = {{ starts = "<folder>", about = "..." }}')
        if step.get("day") != "together" and len(needs or []) < 2:
            raise ValueError(f'{where} ends with a duet, so it needs two there: needs = ["...", "..."] '
                             '(or day = "together")')
        for key in ("starts", "with"):
            if key in duet and needs and duet[key] not in needs:
                raise ValueError(f"{where}: duet {key} = {duet[key]!r} isn't one of needs")
        if duet.get("with") == duet["starts"]:
            raise ValueError(f"{where}: a duet is with someone else (with = {duet['with']!r} starts it too)")
