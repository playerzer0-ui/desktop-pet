"""Startup checks of the character files, for mistakes that would otherwise fail quietly:
each character's moods agreeing across character.toml, persona.md, events.md, her sprites and moves.MOOD_MOVES,
plus roster.toml, story steps and duet files. main() won't start until they're all good.

    python -m desktop.check [character]
"""
import os, re, sys
from mind import lore
from progress import duets, roster
from engine.character import Character, DEFAULT, DEFAULT_OUTFIT, is_character, is_npc, npcs
from desktop import moves
from desktop.body import EMOTES

def persona_moods(text):
    """The '- mood: meaning' lines in persona.md's mood list."""
    start, end = text.find("[mood: X]"), text.find("The user never sees these tags")
    return set(re.findall(r"^- ([a-z]+):", text[start:end], re.M)) if start >= 0 and end > start else set()

def events_moods(text):
    """The comma-separated line under '## Moods' in events.md."""
    found = re.search(r"^## Moods\s*\n+(.+)", text, re.M)
    return {m.strip().lower() for m in found.group(1).split(",") if m.strip()} if found else set()

def mood_problems(character):
    """Every way her mood lists disagree (empty = all good)."""
    moods = character.moods
    folder = f"character/{'npc/' if character.npc else ''}{character.folder}/"
    lists = {
        folder + "persona.md": persona_moods(character.text("persona.md")),
        f"the '## Moods' line in {folder}events.md": events_moods(character.text("events.md")),
    }
    every = moods | character.story_moods  # story moods need a sprite and a move, but aren't on the lists
    idle_sprites = {a["sprite"] for a in character.idle_animations}
    toml = folder + "character.toml"
    problems = []
    for where, found in lists.items():
        if not found:
            problems.append(f"no moods found in {where}")
            continue
        if moods - found:
            problems.append(f"{where} is missing: {', '.join(sorted(moods - found))}")
        if found - moods:
            problems.append(f"{where} has {', '.join(sorted(found - moods))}, which {toml} doesn't")
    default_dir = character.outfit_dir(DEFAULT_OUTFIT)
    if not os.path.isdir(default_dir):
        problems.append(f"{folder}sprites/{DEFAULT_OUTFIT}/ is missing")
    else:
        sprites = {name[:-4] for name in os.listdir(default_dir) if name.endswith(".png")}
        if every - sprites:
            problems.append(f"{folder}sprites/{DEFAULT_OUTFIT}/ is missing: {', '.join(sorted(every - sprites))}")
        extra = sprites - every - idle_sprites
        if extra:
            problems.append(f"{folder}sprites/{DEFAULT_OUTFIT}/ has {', '.join(sorted(extra))}, which {toml} doesn't "
                            "(add it to moods, story_moods, or [[idle_animations]])")
    for outfit in character.outfits():
        if outfit == DEFAULT_OUTFIT:
            continue
        outfit_sprites = {name[:-4] for name in os.listdir(character.outfit_dir(outfit)) if name.endswith(".png")}
        if moods - outfit_sprites:
            problems.append(f"{folder}sprites/{outfit}/ is missing: {', '.join(sorted(moods - outfit_sprites))}")
        extra = outfit_sprites - every - idle_sprites
        if extra:
            problems.append(f"{folder}sprites/{outfit}/ has {', '.join(sorted(extra))}, which {toml} doesn't "
                            "(add it to moods, story_moods, or [[idle_animations]])")
    if every - set(moves.MOOD_MOVES):  # shared: a mood only another character has is fine
        problems.append(f"moves.MOOD_MOVES is missing: {', '.join(sorted(every - set(moves.MOOD_MOVES)))}")
    for i, anim in enumerate(character.idle_animations, 1):
        if anim["move"] not in moves.IDLE_ANIMATIONS and anim["move"] not in moves.PRESETS:
            problems.append(f"[[idle_animations]] {i} uses unknown move '{anim['move']}' "
                            "(not in moves.IDLE_ANIMATIONS or moves.PRESETS)")
        if anim["emote"] and anim["emote"] not in EMOTES:
            problems.append(f"[[idle_animations]] {i} uses unknown emote '{anim['emote']}' (not in body.EMOTES)")
    for e in character.events:
        for mood in sorted(e["not_ready_moods"] - moods):
            problems.append(f"event '{e['name']}' waits on mood '{mood}', which {toml} doesn't have")
        if e["mood_after"] and e["mood_after"].lower() not in moods:
            problems.append(f"event '{e['name']}' has Mood after: '{e['mood_after']}', which {toml} doesn't have")
        if e.get("outfit") and not os.path.isdir(character.outfit_dir(e["outfit"])):
            problems.append(f"event '{e['name']}' has Outfit: '{e['outfit']}', "
                            f"but {folder}sprites/{e['outfit']}/ doesn't exist")
    for outfit in sorted(set(getattr(character, "outfit_days", {}).values())):
        if not os.path.isdir(character.outfit_dir(outfit)):
            problems.append(f"[outfit_days] names '{outfit}', but {folder}sprites/{outfit}/ doesn't exist")
    for outfit in sorted(getattr(character, "outfit_descriptions", {})):
        if not os.path.isdir(character.outfit_dir(outfit)):
            problems.append(f"[outfits] names '{outfit}', but {folder}sprites/{outfit}/ doesn't exist")
    return problems

def card_problems(character):
    """Cards in [cards] with no picture in items/, and pictures of cards that aren't in [cards]."""
    if not character.cards:
        return []
    folder = f"character/{character.folder}/"
    files = os.listdir(character.items) if os.path.isdir(character.items) else []
    pictures = {name[:-4].lower() for name in files if name.lower().endswith(".png")}
    wanted, problems = {name.lower() for name in character.cards} | {"back"}, []
    if wanted - pictures:
        problems.append(f"{folder}items/ is missing: {', '.join(sorted(wanted - pictures))}")
    if pictures - wanted:
        problems.append(f"[cards] in {folder}character.toml is missing: {', '.join(sorted(pictures - wanted))}")
    return problems

def lore_problems(character):
    """lore.md sections with "words:" but no "in short:" at some stage: her prompt wouldn't know the topic exists."""
    problems = []
    for stage in range(1, 6):
        prompt, sections = lore.split(character.staged("lore.md", stage))
        for heading in sections:
            if not re.search(rf"^## {re.escape(heading)}\n- ", prompt, re.M):
                problems.append(f"character/{character.folder}/lore.md: '## {heading}' has words: but no "
                                f"'in short:' line by stage {stage}, so her prompt has nothing about it")
    return sorted(set(problems))

def cast_problems(also=()):
    """Every mistake in the cast's files (empty = all good). also = folders opened by name, not in the roster."""
    try:
        r = roster.rules()
    except (ValueError, OSError) as e:
        return [f"character/roster.toml: {e}"]
    cast = [DEFAULT] + [u["who"] for u in r["unlocks"] + r["arrivals"]]
    problems = []
    for folder in cast + [f for f in also if f not in cast] + npcs():
        try:
            c = Character(folder)
        except (ValueError, KeyError, OSError) as e:
            problems.append(f"character/{folder}: {type(e).__name__}: {e}")
            continue
        problems += [f"{c.name}: {p}" for p in mood_problems(c)]
        problems += [f"{c.name}: {p}" for p in lore_problems(c)]
        problems += [f"{c.name}: {p}" for p in card_problems(c)]
        problems += step_problems(c, cast, r["on_screen"])
    problems += duet_problems()  # (a mistake in your today.json isn't one: roster.today ignores it, and says so)
    return problems

def step_problems(character, cast, on_screen):
    """Story steps naming someone not in the cast, or needing more on screen than on_screen allows."""
    problems = []
    for stage, quest in sorted(character.major_quests.items()):
        for i, step in enumerate(quest.get("steps", []), 1):
            where = f"{character.name}'s [major_quests.{stage}] step {i}"
            needs = step.get("needs") or []
            named = needs + [step.get("told_by")] + [step.get("duet", {}).get(k) for k in ("starts", "with")]
            for folder in dict.fromkeys(f for f in named if f):
                if folder not in cast and not (is_npc(folder) and folder in needs):  # (an NPC only comes by needs)
                    problems.append(f"{where} names {folder!r}, who isn't in the cast (character/roster.toml): "
                                    "the step would wait for her forever")
            if len(needs) > on_screen:
                problems.append(f"{where} needs {len(needs)} on the desktop, but on_screen in roster.toml is "
                                f"{on_screen}")
    return problems

def duet_problems():
    """Duet files with a bad name, the same pair twice, or a mistake inside."""
    problems, seen = [], {}
    for name in sorted(os.listdir(duets.DUET_DIR)) if os.path.isdir(duets.DUET_DIR) else []:
        if not name.endswith(".toml"):
            continue
        folders = name[:-5].split("-", 1)
        if len(folders) != 2 or not all(is_character(f) or is_npc(f) for f in folders):
            problems.append(f"character/duets/{name}: its name should be <folder>-<folder>.toml, two characters "
                            "in character/ (or character/npc/)")
            continue
        pair = frozenset(folders)
        if pair in seen:
            problems.append(f"character/duets/{name} and {seen[pair]} are the same pair: only one of them is used")
            continue
        seen[pair] = name
        try:
            topics = duets.Pair(os.path.join(duets.DUET_DIR, name)).topics
        except (ValueError, KeyError, OSError) as e:
            problems.append(f"character/duets/{name}: {e}")
            continue
        for i, topic in enumerate(topics, 1):  # (only the one who starts is told the topic, so it's her card)
            card = duets.card(topic)
            if card and card[0] not in {c.lower() for c in Character(topic["starts"]).cards}:
                problems.append(f"character/duets/{name}: topic {i} card = {topic['card']!r} isn't one of "
                                f"{topic['starts']}'s cards ([cards] in her character.toml)")
    return problems

if __name__ == "__main__":
    found = cast_problems(also=sys.argv[1:2])
    print("\n".join(found) or "the cast's files are all good")
