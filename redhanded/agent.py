"""The agent loop: a model, a few tools and a sandbox.

A stage ends only when the model hands in its work through the stage's own
tool and the check behind that tool accepts it. A check is normal code. What it
refuses goes back to the model with the reason.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from .llm import Model, Reply, TooLong
from .sandbox import Sandbox

OUTPUT_LIMIT = 6000
HISTORY_LIMIT = 44_000  # tokens; above it, old tool outputs are cut


def tool(name: str, description: str, **fields: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {k: {"type": "string", "description": v} for k, v in fields.items()},
                "required": list(fields),
            },
        },
    }


BASH = tool(
    "bash",
    "Run a shell command in the project folder. Each call is a new shell. No internet. "
    "Read files with sed -n, search with grep -rn.",
    command="The command",
)
EDIT = tool(
    "edit",
    "Replace one piece of text in a file. `old` must occur exactly once. To create a file, leave `old` empty.",
    path="File, relative to the project folder",
    old="Exact text to replace, including its indentation",
    new="Text to put in its place",
)


@dataclass
class Stage:
    name: str
    prompt: str
    finish: dict  # the tool that hands the work in
    check: Callable[[dict], str | None]  # returns None to accept, or the reason for refusing
    max_turns: int = 30
    last_call: bool = False  # offer nothing but handing in when the turns are nearly over


class Agent:
    """One conversation in one sandbox. Several stages can follow each other in it."""

    def __init__(self, model: Model, box: Sandbox, system: str, log: Callable[..., None]):
        self.model = model
        self.box = box
        self.log = log
        self.messages = [{"role": "system", "content": system}]
        self.new_tokens = 0
        self.turns = 0

    def run(self, stage: Stage) -> bool:
        """Works on a stage until its check accepts the result. False when the turns run out."""
        tools = [BASH, EDIT, stage.finish]
        finish = stage.finish["function"]["name"]
        self.messages.append({"role": "user", "content": stage.prompt})
        self.log("stage", name=stage.name, prompt=stage.prompt)
        silent = 0
        for turn in range(stage.max_turns):
            left = stage.max_turns - turn - 1
            started = time.time()
            # Many good results were never handed in. So near the end there is nothing else left to do.
            last_call = stage.last_call and left in (4, 0)
            reply = self._ask([stage.finish] if last_call else tools)
            if reply is None:
                return False
            self.turns += 1
            self.new_tokens += reply.new_tokens
            self.messages.append(reply.message | {"role": "assistant"})
            self.log(
                "think", text=reply.text, thinking=reply.thinking, seconds=round(time.time() - started, 1),
                tokens=reply.new_tokens,
            )  # fmt: skip
            if not reply.calls:
                silent += 1
                if silent == 3:
                    return False
                self.messages.append(
                    {"role": "user", "content": f"Go on with a tool. When you are done, call `{finish}`."}
                )
                continue
            silent = 0
            accepted = False
            for call in reply.calls:
                if call["name"] == finish and call["args"] is not None:
                    refusal = stage.check(call["args"])
                    accepted = refusal is None
                    output = "Accepted." if accepted else f"Not accepted. {refusal}"
                    self.log("hand_in", stage=stage.name, args=call["args"], accepted=accepted, reason=refusal)
                else:
                    output = self.use(call)
                if not accepted and left in (10, 5, 2):
                    output += f"\n\n({left} turns left. Hand in with `{finish}` before they run out.)"
                self.messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
            if accepted:
                return True
            if reply.prompt_tokens > HISTORY_LIMIT:
                self._shorten()
        return False

    def use(self, call: dict) -> str:
        name, args = call["name"], call["args"]
        if args is None:
            return "The arguments were not valid JSON. Try again."
        try:
            if name == "bash":
                result = self.box.run(args["command"])
                output = clip(result.output) or "(no output)"
                if result.code:
                    output += f"\n(exit code {result.code})"
            elif name == "edit":
                output = edit(self.box, args["path"], args["old"], args["new"])
            else:
                output = f"There is no tool called {name}."
        except KeyError as missing:
            output = f"The argument {missing} is missing."
        self.log("tool", tool=name, args=args, output=output)
        return output

    def _ask(self, tools: list[dict]) -> Reply | None:
        try:
            return self.model.ask(self.messages, tools)
        except TooLong:
            self._shorten(keep=2)
        try:
            return self.model.ask(self.messages, tools)
        except TooLong:
            return None

    def _shorten(self, keep: int | None = None):
        """Cuts the older outputs of the conversation, normally two thirds of them."""
        outputs = [m for m in self.messages if m["role"] == "tool"]
        for message in outputs[: len(outputs) * 2 // 3 if keep is None else -keep]:
            if len(message["content"]) > 400:
                message["content"] = message["content"][:300] + "\n(older output, cut to save space)"


def edit(box: Sandbox, path: str, old: str, new: str) -> str:
    content = box.read(path)
    if not old:
        if content:
            return f"{path} already exists. Give the text to replace in `old`."
        result = box.write(path, new)
        return f"Created {path}." if result.code == 0 else clip(result.output)
    if content is None:
        return f"There is no file {path}."
    count = content.count(old)
    if count != 1:
        hint = "Copy it exactly from the file." if count == 0 else "Add more lines around it."
        return f"`old` occurs {count} times in {path}, not once. {hint}"
    start = content[: content.index(old)].count("\n")
    content = content.replace(old, new)
    result = box.write(path, content)
    if result.code:
        return clip(result.output)
    lines = content.splitlines()
    first, last = max(0, start - 3), start + new.count("\n") + 4
    shown = "\n".join(f"{n + 1:5} {lines[n]}" for n in range(first, min(last, len(lines))))
    return f"Changed {path}:\n{clip(shown, 2500)}"


def clip(text: str, limit: int = OUTPUT_LIMIT) -> str:
    text = text.rstrip()
    if len(text) <= limit:
        return text
    head, tail = limit * 2 // 5, limit * 3 // 5
    return f"{text[:head]}\n\n(... {len(text) - limit} characters left out ...)\n\n{text[-tail:]}"
