"""Run graphql-core on its own large fixtures and on a made-up query of the same size, and count each step."""

import hashlib
import sys
import time
from collections.abc import Callable
from pathlib import Path

from graphql import (
    DocumentNode,
    ExecutionResult,
    GraphQLSchema,
    build_schema,
    execute_sync,
    parse,
    print_ast,
    validate,
)

from counter import spent

SDL = """
type Query { organization(id: ID!, note: String): Organization }
type Organization { id: ID! name: String description: String owner: User members(first: Int, after: String): [User!]! teams(first: Int): [Team!]! }
type User { id: ID! login: String email: String avatarUrl(size: Int): String }
type Team { id: ID! name: String members(first: Int): [User!]! }
"""

USER = {"id": "u", "login": "login", "email": "mail", "avatarUrl": "url"}
ORGANIZATION = {
    "id": "o",
    "name": "name",
    "description": "text",
    "owner": USER,
    "members": [USER] * 5,
    "teams": [{"id": "t", "name": "team", "members": [USER] * 3}] * 3,
}


def block(index: int) -> str:
    user = "{ id login email avatarUrl(size: 40) }"
    return (
        f'org{index}: organization(id: "org-{index}", note: "note {index}") {{ id name description owner {user} '
        f"members(first: 5) {user} teams(first: 3) {{ id name members(first: 3) {user} }} }}"
    )


def step[T](name: str, work: Callable[[], T], digest: Callable[[T], str]) -> T:
    work()
    results: list[T] = []
    count = spent(lambda: results.append(work()))
    began = time.process_time()
    work()
    seconds = time.process_time() - began
    print(
        f"{name:28} {count / 1e6:9.1f} M {1000 * seconds:9.1f} ms  {hashlib.sha256(digest(results[0]).encode()).hexdigest()[:12]}"
    )
    return results[0]


def shown(document: DocumentNode) -> str:
    return str(print_ast(document)) + repr(document.to_dict(locations=True))


def answered(schema: GraphQLSchema, query: str) -> ExecutionResult:
    document = parse(query)
    errors = validate(schema, document)
    if errors:
        raise ValueError(errors[0])
    return execute_sync(schema, document, {"organization": ORGANIZATION})


def main(fixtures: Path) -> None:
    large, sdl = (
        (fixtures / "large_query.graphql").read_text(),
        (fixtures / "github_schema.graphql").read_text(),
    )
    step("parse the large query", lambda: parse(large), shown)
    step("parse the GitHub schema", lambda: parse(sdl), shown)
    schema = build_schema(SDL)
    query = "{" + "\n".join(map(block, range(480))) + "}"
    print(len(large), len(sdl), len(query), "characters")
    step("parse the made-up query", lambda: parse(query), shown)
    step(
        "parse, validate and execute",
        lambda: answered(schema, query),
        lambda result: repr((result.data, result.errors)),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
