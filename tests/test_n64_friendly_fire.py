"""FRIENDLY FIRE OFF (the menu's CONTENT OPTIONS): which hits take nothing. The rule's own code (source/objects/damage.c,
source/game/game_engine.c), built for this computer beside made-up objects and players, against the rule written down here:
every kind of hit that the game makes, by a teammate, an enemy, the player itself and nobody. Then the menu's row
(port/n64/src/n64_menu.c). No game data.

Run from the repository root: python -m unittest discover -s tests -p test_n64_friendly_fire.py
"""
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
DAMAGE = (ROOT / "source/objects/damage.c").read_text()
ENGINE = (ROOT / "source/game/game_engine.c").read_text()
MENU = (ROOT / "port/n64/src/n64_menu.c").read_text()
GAME = (ROOT / "port/n64/game/n64_game.c").read_text()

NONE = -1
BIPED, VEHICLE, WEAPON, PROJECTILE = range(4)


def function(source, name):
    """a function's whole text: from its first line to the brace that closes it"""
    found = re.search(rf"^[a-z][^\n;{{}}]*\b{name}\([^;{{}}]*\)\n\{{\n.*?^\}}\n", source, re.M | re.S)
    if not found:
        raise AssertionError(f"no function {name}")
    return found[0]


# the engine's names that the rule uses, as small as it needs them
WORLD = r"""
#include <stdio.h>
#include <stdlib.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define FLAG(b) (1ul << (b))
#define TEST_FLAG(f, b) (((f) & FLAG(b)) != 0)
#define _object_mask_biped 1
#define _object_mask_vehicle 2
#define _object_mask_all 15
#define _object_mask_unit 3
typedef unsigned char boolean;
typedef float real;
typedef struct { float i, j, k; } real_vector3d;
struct player_datum { long team_index; };
struct _object { long parent_object_index, first_child_object_index, next_object_index, owner_player_index, owner_object_index; short owner_team_index; float shield_vitality;
	real_vector3d translational_velocity, angular_velocity; float bounding_sphere_radius; };
struct _unit { long player_index, driver_object_index; };
struct object_datum { struct _object object; struct _unit unit; int type, there; };
#define unit_datum object_datum
struct damage_data { long owner_player_index, owner_object_index; short owner_team_index; };
static struct object_datum objects[64];
static struct player_datum players[16];
static struct { struct { boolean teams; unsigned long flags; } universal_variant; } global_variant;
static void *game_engine;
static void *object_try_and_get_and_verify_type(long i, unsigned long mask)
{
	return i >= 0 && i < 64 && objects[i].there && mask >> objects[i].type & 1 ? &objects[i] : 0;
}
#define object_try_and_get(i) ((struct object_datum *)object_try_and_get_and_verify_type(i, _object_mask_all))
#define object_get(i) (object_try_and_get(i) ? object_try_and_get(i) : (exit(5), (struct object_datum *)0))
#define unit_try_and_get(i) ((struct object_datum *)object_try_and_get_and_verify_type(i, _object_mask_unit))
static struct object_datum *unit_get(long i)
{
	struct object_datum *unit = unit_try_and_get(i);

	if (!unit)
		exit(3);
	return unit;
}
static struct player_datum *player_get(long i) { if (i < 0 || i > 15) exit(4); return &players[i]; }
static long player_index_from_unit_index(long i) { return unit_get(i)->unit.player_index; }
static float magnitude3d(real_vector3d const *v) { return __builtin_sqrtf(v->i * v->i + v->j * v->j + v->k * v->k); }
"""

# a line of input: "engine <there> <teams> <flags>", "player <n> <team>", "object <n> <type> <parent> <player> <driver> <owner
# player> <owner team> <speed> <spin>", "gone <n>"; "hit <object> <owner player> <owner object> <owner team> <shooter>": 1
# where it takes nothing; "move <vehicle> <player>", "push <vehicle> <vehicle>": the first one's team after it
MAIN = r"""
int main(void)
{
	char line[200];

	while (fgets(line, sizeof(line), stdin))
	{
		long a, b, c, d, e, f, g;
		float speed, spin;

		if (sscanf(line, "engine %ld %ld %ld", &a, &b, &c) == 3)
			game_engine = a ? players : 0, global_variant.universal_variant.teams = b, global_variant.universal_variant.flags = c;
		else if (sscanf(line, "player %ld %ld", &a, &b) == 2)
			players[a].team_index = b;
		else if (sscanf(line, "object %ld %ld %ld %ld %ld %ld %ld %f %f", &a, &b, &c, &d, &e, &f, &g, &speed, &spin) == 9)
			objects[a] = (struct object_datum){{c, NONE, NONE, f, NONE, g, 1.f, {speed, 0.f, 0.f}, {0.f, spin, 0.f}, 2.f}, {d, e}, b, 1};
		else if (sscanf(line, "gone %ld", &a) == 1)
			objects[a].there = 0;
		else if (sscanf(line, "hit %ld %ld %ld %ld %ld", &a, &b, &c, &d, &e) == 5)
		{
			struct damage_data damage = {b, c, d};

			for (c = 0; c < 64; c++)
				objects[c].object.first_child_object_index = objects[c].object.next_object_index = NONE;
			for (c = 0; c < 64; c++)
				if (objects[c].there && (d = objects[c].object.parent_object_index) != NONE)
					objects[c].object.next_object_index = objects[d].object.first_child_object_index, objects[d].object.first_child_object_index = c;
			n64_damage_shooter = e;
			printf("%d\n", damage_is_teammates(&damage, a));
			n64_damage_shooter = NONE;
		}
		else if (sscanf(line, "move %ld %ld", &a, &b) == 2)
		{
			n64_vehicle_moved_by(a, b);
			printf("%d\n", objects[a].object.owner_team_index);
		}
		else if (sscanf(line, "stick %ld %ld", &a, &b) == 2)
			printf("%d\n", n64_shot_is_teammates(a, b));
		else if (sscanf(line, "push %ld %ld", &a, &b) == 2)
		{
			n64_vehicle_moved_by_vehicle(a, b);
			printf("%d\n", objects[a].object.owner_team_index);
		}
	}
	return 0;
}
"""


def program(damage=DAMAGE, engine=ENGINE):
    bit = re.search(r"_game_variant_n64_no_friendly_fire_bit = (\d+)", (ROOT / "source/game/game_engine.h").read_text())[1]
    return "\n".join((WORLD, f"#define _game_variant_n64_no_friendly_fire_bit {bit}", function(engine, "game_engine_no_friendly_fire"),
                      function(damage, "get_player_index_from_object_or_parents"), "long n64_damage_shooter = NONE;",
                      function(damage, "damage_get_player_index"), function(damage, "damage_is_teammates"),
                      function(damage, "n64_shot_is_teammates"), function(damage, "vehicle_stands_empty"), function(damage, "n64_vehicle_moved_by"),
                      function(damage, "n64_vehicle_moved_by_vehicle"), MAIN))


OFF = 1 << 16
REST = 1 / 30  # what physics.c calls at rest: every part of a vehicle slower than this, units a tick


class World:
    """eight players, two teams, each with a body; vehicles; and what the rule says of a hit"""

    def __init__(self, seed, off=True, teams=True, engine=True):
        r = self.random = random.Random(seed)
        self.on = off and teams and engine
        self.lines = [f"engine {int(engine)} {int(teams)} {(OFF if off else 0) | r.choice((0, 3, 0x22, 0xF))}"]
        self.team = [r.randrange(2) for _ in range(8)]
        self.team[:3] = 0, 0, 1
        self.lines += [f"player {p} {t}" for p, t in enumerate(self.team)]
        self.objects, self.expected = {}, []

    def put(self, n, kind, parent=NONE, player=NONE, driver=NONE, owner=NONE, team=NONE, speed=0.0, spin=0.0):
        self.objects[n] = dict(driver=driver, team=team, speed=speed, spin=spin)
        self.lines.append(f"object {n} {kind} {parent} {player} {driver} {owner} {team} {speed} {spin}")

    def body(self, p, vehicle=NONE, dead=False):
        self.put(p, BIPED, vehicle, NONE if dead else p, owner=p, team=self.team[p])

    def hit(self, target, victim, shooter=None, by=None, **damage):
        """target: the object; victim, shooter: the players the rule must see (victim: a tuple of those in a vehicle that is hit);
        by: the team of an empty vehicle; damage: what the game's damage names (gone: the shooter, whose body no longer is)"""
        d = {"player": NONE, "object": NONE, "team": NONE, "gone": NONE, **damage}
        self.lines.append(f"hit {target} {d['player']} {d['object']} {d['team']} {d['gone']}")
        victims = victim if isinstance(victim, tuple) else () if victim is None else (victim,)
        team = self.team[shooter] if shooter is not None else by
        nothing = self.on and any(shooter != v and team == self.team[v] for v in victims)
        self.expected.append(int(nothing))

    def stick(self, flame, shooter, victim):
        """a flame that burns on somebody: it keeps the burning edge of the screen on, but for a teammate's"""
        self.put(flame, PROJECTILE, victim, owner=shooter)
        self.lines.append(f"stick {flame} {victim}")
        self.expected.append(int(self.on and shooter != victim and self.team[shooter] == self.team[victim]))
        self.lines.append(f"gone {flame}")

    def still(self, n):
        """empty, and at rest: no part of it (up to 2 units from its middle) as fast as what hurts or pushes"""
        v = self.objects[n]
        return v["driver"] == NONE and v["speed"] + 2 * v["spin"] < REST

    def move(self, vehicle, player=NONE, other=NONE):
        """a player's blow or blast on a vehicle, or another vehicle that drives into it"""
        v = self.objects[vehicle]
        self.lines.append(f"move {vehicle} {player}" if other == NONE else f"push {vehicle} {other}")
        if self.on and self.still(vehicle):
            if player != NONE:
                v["team"] = self.team[player]
            elif other != NONE and not self.still(other):
                v["team"] = self.objects[other]["team"]
        self.expected.append(v["team"])
        return v["team"]


def play(world):
    """each kind of hit once, by random players on random ones"""
    r = world.random
    for p in range(8):
        world.body(p)
    for _ in range(40):
        a, v = r.randrange(8), r.randrange(8)
        body = dict(player=a, object=a, team=world.team[a])
        # a shot, a blow, a flag's or the ball's, a needle that goes off later, a flame that sticks: the damage names all three
        world.hit(v, v, a, **body)
        world.stick(29, a, v)
        # the shooter died, its body is still there (no player's any more), and is gone
        world.body(a, dead=True)
        if a != v:
            world.hit(v, v, a, **body)
            world.hit(v, v, a, player=a, object=60, team=world.team[a])
        # its grenade goes off after that: an explosion that names nobody
        if a != v:
            world.hit(v, v, a, gone=a)
        # an explosion of nobody's, a fall
        world.body(a)
        world.hit(v, v)
        # damage that names only the unit
        world.hit(v, v, a, object=a)
        # the weapon in a player's hands
        world.put(20, WEAPON, v)
        world.hit(20, v, a, **body)
        # things that are no player's: a vehicle, a weapon on the ground, a body
        world.put(21, VEHICLE)
        world.put(22, WEAPON)
        world.hit(r.choice((21, 22)), None, a, **body)
        if a != v:
            world.body(v, dead=True)
            world.hit(v, None, a, **body)
            world.body(v)
        # a vehicle over somebody: with its driver (physics.c names the driver), and without (its own team, no player)
        world.put(23, VEHICLE, driver=a, team=world.team[a])
        if a != v:
            world.hit(v, v, a, **body)
        left = r.choice((NONE, 0, 1))
        world.put(23, VEHICLE, team=left)
        world.hit(v, v, by=left, object=23, team=left)
        # one that somebody pushes: at rest, rolling, spinning on its place, with a driver
        def vehicle(n):
            world.put(n, VEHICLE, driver=r.choice((NONE, NONE, a)), team=r.choice((NONE, 0, 1)), speed=r.choice((0.0, 0.0, 0.01, 0.03, 0.04, 0.06, 0.4)),
                      spin=r.choice((0.0, 0.0, 0.01, 0.03, 0.3)))
        vehicle(24)
        team = world.move(24, r.choice((NONE, a)))
        world.hit(v, v, by=team, object=24, team=team)
        # or that another one runs into (each of the two is asked: physics.c)
        vehicle(24)
        vehicle(27)
        for pushed, other in ((24, 27), (27, 24)):
            team = world.move(pushed, other=other)
            world.hit(v, v, by=team, object=pushed, team=team)
        # somebody in a vehicle: a shot at the rider; a shot by its gunner
        world.put(25, VEHICLE, driver=v, team=world.team[v])
        world.body(v, vehicle=25)
        world.hit(v, v, a, **body)
        # a blast on the vehicle itself, with a second one in it, with a dead one, with a weapon; by one of them; a vehicle's
        world.hit(25, (v,), a, **body)
        w = r.randrange(8)
        if w != v:
            world.body(w, vehicle=25)
            world.put(28, WEAPON, 25)
            world.hit(25, (v, w), a, **body)
            world.hit(25, (v, w), v, player=v, object=v, team=world.team[v])
            world.hit(25, (v, w), None, 0, object=23, team=0)
            world.hit(25, (v, w))
            world.body(v, vehicle=25, dead=True)
            world.hit(25, (w,), a, **body)
            world.lines.append("gone 28")
            world.body(w)
        world.body(v)
        # a thing of the map with a team of its own (not a vehicle) hurts all
        world.put(26, WEAPON, team=world.team[v])
        world.hit(v, v, object=26, team=world.team[v])
        # and so does what else is hurt while a shot goes off
        world.hit(v, v, object=26, gone=a)


@unittest.skipUnless(CC, "no C compiler")
class Rule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.count = 0

    def build(self, text):
        type(self).count += 1
        path = Path(self.folder.name) / f"rule{self.count}"
        path.with_suffix(".c").write_text(text)
        subprocess.run([CC, "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", "-o", path, path.with_suffix(".c"), "-lm"],
                       check=True)
        return path

    @staticmethod
    def worlds():
        out = [World(s) for s in range(12)]
        out += [World(50, off=False), World(51, teams=False), World(52, engine=False), World(53, off=False, teams=False)]
        for world in out:
            play(world)
        return out

    @staticmethod
    def answers(path, world):
        out = subprocess.run([path], input="\n".join(world.lines) + "\n", capture_output=True, text=True, check=False)
        return [int(x) for x in out.stdout.split()] if out.returncode == 0 else None

    def test_every_hit(self):
        path = self.build(program())
        kinds = set()
        for number, world in enumerate(self.worlds()):
            with self.subTest(world=number):
                self.assertEqual(self.answers(path, world), world.expected)
                kinds.update(world.expected if world.on else ())
        self.assertTrue({0, 1} <= kinds)

    def test_planted_faults(self):
        """each part of the rule matters: without it a hit is judged wrongly"""
        faults = (
            ("return player_index != damaged_player_index && ", "return "),  # one's own hits
            (" && player_index != damaged_player_index &&\n", " &&\n"),  # and on the vehicle that carries oneself
            ("damaged_player_index != NONE && player_index", "player_index"),  # a dead rider
            ("rider_index != NONE;", "0;"),
            ("object_try_and_get_and_verify_type(rider_index, _object_mask_biped)", "1"),
            ("player_index = n64_damage_shooter;", ";"),  # the shooter's body is gone
            (" && damage->owner_object_index == NONE)\n\t\tplayer_index = n64", ")\n\t\tplayer_index = n64"),
            ("player_index = get_player_index_from_object_or_parents(damage->owner_object_index);", ";"),
            ("team_index = damage->owner_team_index;", ";"),  # a vehicle without a driver
            ("damage->owner_object_index, _object_mask_vehicle", "damage->owner_object_index, _object_mask_all"),
            ("if (team_index == NONE)\n\t\treturn FALSE;", "if (team_index == NONE)\n\t\tteam_index = 0;"),
            ("&& team_index == player_get(damaged_player_index)->team_index;", ";"),
            ("&&\n\t\t\t\tteam_index == player_get(damaged_player_index)->team_index)", ")"),
            ("if (!game_engine_no_friendly_fire())\n\t\treturn FALSE;", ""),
            ("vehicle->unit.driver_object_index == NONE &&", ""),
            ("magnitude3d(&vehicle->object.translational_velocity) +\n", ""),
            (" * vehicle->object.bounding_sphere_radius <", " * 0 <"),
            ("< 0.033333334f;", "< 0.06666667f;"),
            ("damage.owner_player_index = projectile->object.owner_player_index;\n\treturn", "damage.owner_player_index = NONE;\n\treturn"),
            ("vehicle_stands_empty(vehicle) && !vehicle_stands_empty(other_vehicle)", "vehicle_stands_empty(vehicle)"),
            ("vehicle_stands_empty(vehicle) && !vehicle_stands_empty(other_vehicle)", "!vehicle_stands_empty(other_vehicle)"),
            ("if (player_index != NONE && game_engine_no_friendly_fire())", "if (player_index != NONE)"),
            ("\tif (game_engine_no_friendly_fire())\n", "\tif (1)\n"),
            ("object_index = object->object.parent_object_index;", "break;"),
        )
        for old, new in faults:
            with self.subTest(fault=old):
                self.assertEqual(DAMAGE.count(old), 1)
                path = self.build(program(DAMAGE.replace(old, new)))
                self.assertTrue(any(self.answers(path, w) != w.expected for w in self.worlds()))
        for old, new in ((" && global_variant.universal_variant.teams &&\n", " &&\n"), ("return game_engine && global", "return global")):
            with self.subTest(fault=old):
                text = function(ENGINE, "game_engine_no_friendly_fire")
                self.assertIn(old, text)
                path = self.build(program(engine=ENGINE.replace(text, text.replace(old, new))))
                self.assertTrue(any(self.answers(path, w) != w.expected for w in self.worlds()))


class Places(unittest.TestCase):
    """where the rule stands in the game's code"""

    def test_before_anything_is_felt(self):
        """no flash, no push, no loss: the hit ends before the first of them"""
        body = function(DAMAGE, "object_cause_damage")
        rule = body.index("if (damage_is_teammates(damage, object_index))")
        for later in ("player_effect_start(", "ai_adjust_damage(", "object_damage_shield(", "object_damage_body(", "object_deplete_body(",
                      "object_damage_aftermath(", "n64_unit_burns("):
            self.assertLess(rule, body.index(later), later)

    def test_no_other_way_to_lose(self):
        """shields and health go down only where the rule has let the hit pass: a new place must be looked at"""
        found = {}
        for path in (*(ROOT / "source").rglob("*.c"), *(ROOT / "port/n64/game").glob("*.c")):
            if path.parent.name in ("ai", "hs"):  # the campaign's scripts
                continue
            for text in re.findall(r"object\.(?:shield|body)_vitality\s*(?:-=|=(?!=))[^;]*;", path.read_text(errors="replace")):
                if not text.endswith(" = 1.f;"):
                    found[path.name] = found.get(path.name, 0) + 1
        self.assertEqual(found, {
            "damage.c": 16,  # object_cause_damage's, a new body's, a shield that charges
            "units.c": 3, "unit_scripting_commands.c": 2,  # the campaign's: a body placed there, its scripts
            "players.c": 2,  # a starting profile's, the campaign's too
            "game_engine.c": 1,  # SHIELDS OFF
            "n64_online_game.c": 3,  # an online game's: the Link's numbers
        })

    def test_vehicles_that_push_each_other(self):
        """both are asked before either is pushed; the second only where it can be moved"""
        text = (ROOT / "source/physics/physics.c").read_text()
        body = function(text, "physics_compute_vehicle_collision")
        first = body.index("n64_vehicle_moved_by_vehicle(instance0->object_index, instance1->object_index);")
        fixed = body.index("if (!(instance1->physics->radius > 0.0f))")
        second = body.index("n64_vehicle_moved_by_vehicle(instance1->object_index, instance0->object_index);")
        self.assertTrue(body.index("\tif (collision)\n") < first < body.index("add_vectors3d(&object0->vehicle.collision_force") < fixed)
        self.assertTrue(fixed < second < body.index("add_vectors3d(&object1->vehicle.collision_force"))

    def test_the_shooter_is_named_while_its_shot_goes_off(self):
        text = (ROOT / "source/items/projectiles.c").read_text()
        body = function(text, "projectile_detonate")
        first, last = body.index("n64_damage_shooter = projectile->object.owner_player_index;"), body.index("n64_damage_shooter = NONE;")
        effects = [m.start() for m in re.finditer(r"effect_new_\w+\(", body)]
        self.assertEqual(len(effects), 2)
        self.assertTrue(all(first < at < last for at in effects))
        self.assertNotIn("return", body[first:last])
        # and a teammate's flame that sticks to somebody does not keep their screen burning
        self.assertRegex(function(text, "n64_flame_tick"), r"parent_object_index != NONE &&\n\t\t!n64_shot_is_teammates\(projectile_index, "
                                                           r"projectile->object\.parent_object_index\)\)\n\t\tn64_unit_burns\(")


class Menu(unittest.TestCase):
    def test_the_choice(self):
        """not in Firefight; and the bit is always written, not only set: Team Oddball's variant starts with undefined flags"""
        self.assertRegex(GAME, r"\n\tSET_FLAG\(variant\.universal_variant\.flags, _game_variant_n64_no_friendly_fire_bit,\n"
                               r"\t\t!n64_choice\.firefight && n64_choice\.no_friendly_fire\);")
        written = GAME.index("_game_variant_n64_no_friendly_fire_bit")
        self.assertLess(GAME.index("variant = *game_engine_get_variant_by_name(&temporary_variant, variant_name);"), written)
        self.assertLess(written, GAME.index("game_set_game_variant(&variant);", written))

    def test_all_rows_fit(self):
        """the page shows its rows without a scroll bar"""
        rows = re.search(r"enum \{ (CONTENT_WEAPONS,.*?) CONTENT_COUNT \};", MENU, re.S)[1].split()
        groups = re.search(r"content_groups\[\] = \{(.*?)\};", MENU, re.S)[1].count('"') // 2
        top, end, group, pitch = map(int, re.search(r"group_list\(80, 560, (\d+), (\d+), (\d+), (\d+), content_groups", MENU).groups())
        back = int(re.search(r"#define GROUP_BACK_PITCH (\d+)", MENU)[1])
        self.assertEqual(rows.count("CONTENT_FRIENDLY,"), 1)
        self.assertLessEqual(groups * group + (len(rows) - 1) * pitch + back, end - top)


if __name__ == "__main__":
    unittest.main()
