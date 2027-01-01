"""Which modules (.dso) each cartridge's program has beside it, by the program's folder in the ROM Builder's package.

tools/n64_build.py builds them, and tests/test_n64_release.py compares this list with what it builds. A program plays on
without a module that is not there and shows nothing (no bots, no LIVE SCORE, no carnage report), and stops with a text
without the menu's: package_rombuilder.py asks missing() before it takes the files along."""

EVERY = ("hudzoom.dso", "loading.dso", "menu.dso", "projectiles.dso", "projectiles_full.dso", "titlestars.dso", "weapons.dso")
GAME_TYPES = (*EVERY, "glass.dso", "screencheat.dso")
OWN_GAMES = (*GAME_TYPES, "bots.dso", "bots_objectives.dso", "report.dso", "score.dso")
MODULES = {"multiplayer": OWN_GAMES, "campaign": EVERY, "online": GAME_TYPES, "custom": OWN_GAMES, "pc-expansion": OWN_GAMES,
           "map-packs": (*OWN_GAMES, "pack.dso")}
# the program's symbols, which a module is linked against as it loads
SYMBOLS = "halo.msym"


def missing(program, folder):
    """the names of the modules, and of their symbols, that are not in the folder of this program (a key of MODULES)"""
    return [name for name in (*MODULES[program], SYMBOLS) if not (folder / name).is_file()]
