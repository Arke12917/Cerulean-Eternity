# Checks that a patch changed what it meant to and nothing else.
# It compares the instruction listings (`luac -l -l`) of a chunk before and after.
# A chunk is a tree of functions, and the listing prints them one after another.
# A patch to one function must leave every other function's listing as it was.
# Stripped bytecode has no names, so a function is known by its position in that list.
from dataclasses import dataclass
from typing import List
import re

# The line that starts the listing of one function: the chunk's main function, or a nested `function <...>`.
FUNCTION_HEADER = re.compile(r"^(main|function) <")
# A memory address as `luac` prints it.
# It appears in a function's header and in each CLOSURE comment.
# It is also in the `constants`, `locals` and `upvalues` lines.
# It changes from run to run, so every one is removed before listings are compared.
ADDRESS = re.compile(r"0x[0-9a-fA-F]+")
# The first and last line of a function in the header (`<?:1929,1934>`).
# Even stripped bytecode keeps them, so a patch that adds lines to one function shifts them in every function after it.
# They say nothing about what the function does, so they are removed before listings are compared.
LINE_RANGE = re.compile(r":\d+,\d+>")


# What a comparison of two listings found.
@dataclass
class Isolation:
    # The positions (in the new listing) of the functions whose listing differs from the old one at the same position.
    changed: List[int]
    # How many functions the old chunk had.
    old_total: int
    # How many functions the new chunk has.
    new_total: int

    # True when the patch added or removed no function, so the positions line up and `changed` is exactly what the patch touched.
    def aligned(self) -> bool:
        return self.old_total == self.new_total


# The listing split into one text per function, in the order `luac` prints them, without the addresses.
def split_functions(listing: str) -> List[str]:
    functions: List[List[str]] = []
    for line in listing.split("\n"):
        if FUNCTION_HEADER.match(line):
            functions.append([])
        if functions:
            functions[-1].append(LINE_RANGE.sub(">", ADDRESS.sub("", line)))
    return ["\n".join(lines).strip() for lines in functions]


# Compares the listing of a chunk before a patch with its listing after.
def compare(old_listing: str, new_listing: str) -> Isolation:
    old, new = split_functions(old_listing), split_functions(new_listing)
    changed = [i for i, text in enumerate(new) if i >= len(old) or old[i] != text]
    return Isolation(changed, len(old), len(new))
