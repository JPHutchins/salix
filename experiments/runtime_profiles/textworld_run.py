"""Make a TextWorld game with the sizes of its own benchmark, then play it with random admissible commands."""

import hashlib
import sys
import time
from collections.abc import Callable
from pathlib import Path

import textworld
import textworld.agents
from textworld import EnvInfos, GameOptions
from textworld.generator import compile_game, make_game
from textworld.generator.game import Game

from counter import spent


def step[T](name: str, work: Callable[[], T], digest: Callable[[T], str]) -> T:
    results: list[T] = []
    began = time.process_time()
    count = spent(lambda: results.append(work()))
    seconds = time.process_time() - began
    print(
        f"{name:32} {count / 1e6:10.1f} M {seconds:8.2f} s  {hashlib.sha256(digest(results[0]).encode()).hexdigest()[:12]}",
        flush=True,
    )
    return results[0]


def options(rooms: int, objects: int, length: int) -> GameOptions:
    made = GameOptions()
    made.seeds = 1234
    made.nb_rooms, made.nb_objects, made.quest_length, made.quest_breadth = (
        rooms,
        objects,
        length,
        1,
    )
    return made


def compiled(game: Game, path: Path) -> str:
    wanted = GameOptions()
    wanted.path = str(path)
    wanted.force_recompile = True
    return str(compile_game(game, wanted))


def play(path: str, steps: int) -> list[str]:
    environment = textworld.start(path, EnvInfos(admissible_commands=True))
    agent = textworld.agents.RandomCommandAgent(seed=2018)
    agent.reset(environment)
    state, reward, done = environment.reset(), 0, False
    log: list[str] = []
    for _ in range(steps):
        command = agent.act(state, reward, done)
        log.append(f"{command}|{len(state.admissible_commands)}")
        state, reward, done = environment.step(command)
        if done:
            state, done = environment.reset(), False
    return log


def main(folder: Path, rooms: int, objects: int, length: int, steps: int) -> None:
    game = step(
        "make the game",
        lambda: make_game(options(rooms, objects, length)),
        lambda game: (
            repr(sorted(map(str, game.world.facts)))
            + repr([quest.commands for quest in game.quests])
        ),
    )
    print(len(game.world.facts), "facts")
    path = folder / f"game-{rooms}-{objects}-{length}.z8"
    if not path.exists():
        step("compile it with Inform 7", lambda: compiled(game, path), lambda _: "")
    step(f"{steps} steps", lambda: play(str(path), steps), repr)


if __name__ == "__main__":
    main(Path(sys.argv[1]), *map(int, sys.argv[2:6]))
