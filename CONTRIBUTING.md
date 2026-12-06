# Writing code for Cerulean Eternity

The code was refactored once, by hand, to one set of rules. This guide is those rules, so that new work follows them from the start and no second clean-up is needed. If a rule here gets in your way, change the rule in the same commit as the code, so the guide never disagrees with the code.

## Where code goes

- A game feature goes in `features/<name>/`. The mail feature (`features/mail/`) is the model to copy.
  - `data.py`: its tables and constants. Leave it out when there are none.
  - `rules.py`: its decisions, as plain functions on plain data. It never touches the network, a connection or the clock directly, so it can be tested without any set-up.
  - `gate.py`: the requests it answers on the gate server, in one class that is built once per connection.
  - `fight_*.py`: the parts that act inside a fight.
- `core/` holds only what several features share. Do not put a feature's own code there.
- `gate/` and `fight/` are the two listeners and their shared plumbing: the connection, login, the account store and the saved account data. A game rule does not belong there.
- A feature never imports a session class. It receives what it needs in its constructor (the connection, plus a function for anything that belongs to another feature) and uses the `Connection` protocol in `core/connection.py`. That keeps features testable with a stand-in and stops import cycles.
- A feature lists its own messages in a `register(router)` method (`router.add("c2gs_...", self._on_...)`). Build the object and call `register` where the session is set up (`gate/session_core.py` and the neighbouring `session_*.py` files). A feature that pushes something at login also gets a step in `gate/login_session.py`.
- Game data (tables, ids, texts) is read from the game's own files through `gate/gamedata.py`. Do not copy it into code. A rule that reads "if this id, do that" is a sign that the data should carry it instead.
- Saved account data keeps its shape: the field names and the per-account files do not change unless that is the point of the work, and then it needs a migration.

## Shape of the code

- One function per request: a handler is called `_on_<request>` and does only that request. Shared steps go in a helper.
- A function is at most 60 lines. If it grows past that, it is likely doing multiple things: split it. (this is a strongly requested guideline but not an absolute rule)
- Do not repeat yourself. Before writing a helper, search for one that exists. When the same few lines appear a second time, make them a function used in both places.
- Names say what a thing is. A value that has a meaning is a named constant, never a bare number or string in the middle of code.
- A failure while logging in or pushing a screen is logged and does not stop the rest of login. Say so in the comment when a function swallows an error.
- Do not add a fallback "just in case" that nothing asked for. Code that is not needed is not written.

## Comments

The reader knows the game as a player, but not this code. Every comment is for that reader.

- Use `#` comments. No triple-quoted docstrings.
- Every function and class has a comment on the line directly above it, above any decorator. It says what the function does, what its parameters are, and why it was built that way, in as few words as possible. Do not start the function body with a comment.
- Every declaration of a variable, constant, collection or data type has a comment saying what it is used for and why it has that value. A good name is not enough: `FULL = "6"` is not explained until it says why 6, and why text. The `__slots__` comment is trailing, on the same line.
- Never invent a reason. Trace the value to its source first: the game's client code, a game table, or "this project's own choice". If you cannot find a reason, say so in the comment and report the value instead of dressing it up.
- A comment of several lines breaks only between sentences. One sentence is around 124 characters. If it significantly longer, reword it.
- A comment must still be true after your change. Update it with the code.

## Type hints

- Annotate every parameter and every return value. `Optional[...]` when `None` is allowed.
- A class that would cause an import cycle is imported under `if TYPE_CHECKING:` and written as a quoted name.
- The two session classes are not typed yet: their login-time fields start as `None` and are set later. Take what you need from the `Connection` protocol instead of typing a parameter as a session.
- Run `mypy` over what you changed and add no new errors. A hint that mypy rejects is wrong: fix the code or the hint, do not silence it.

## Tests

- Every rule and every handler has a test in `tests/`. A bug fix starts with a test that fails on the old behaviour.
- Tests use made-up data and stand-ins, so they need neither the game files nor a running server. `tests/support.py` has the helpers: `RecordingPlayer` stands in for a connection and records what is sent, and `import_with` loads a module against stand-in modules and data.
- Each test has a comment saying what it checks. Test the behaviour the player sees (what is sent, what is saved), not how the code does it.
- Run them with:

```
cd tests
python -m unittest discover -s .
```

## Before you commit

1. The tests pass.
2. `ruff check .` is clean.
3. `mypy` shows no new errors.
4. Every new function and declaration has its comment, and none is longer than a line allows.
5. No scratch, backup or generated files are added. Account data, game data and `settings.json` are never committed.
6. The commit message says what changed and why, with a short list when there is more than one part. One kind of change per commit.

When you find a bug that is not yours to fix right now, do not fix it silently and do not leave it unmentioned: write it down where the team keeps its list, with how to reproduce it.
