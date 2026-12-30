"""Turns the results of the benchmark into the data of the web page."""

import json
import re
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = HERE / "results"
DATA = HERE.parent / "web" / "data"
EMAIL = r"(?<![\\\w.+-])(?!git@)[\w.+-]+@(?!example\.|bar\.com)[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|de|eu|io|edu|gov|ai|uk|jp|fr|ch|in|cn|ca|au|nl|it)\b"


def main():
    tasks = json.loads((HERE / "tasks.json").read_text())
    notes = json.loads((HERE / "notes.json").read_text())  # a judgement on each wrong case, made with AI help
    (DATA / "cases").mkdir(parents=True, exist_ok=True)
    for old in (DATA / "cases").glob("*.json"):
        old.unlink()
    index = []
    for task in tasks:
        plain, red = (load(arm, task["id"]) for arm in ("plain", "redhanded"))
        if not plain or not red:
            continue
        number = re.search(r"-(\d+)$", task["id"])[1]
        row = {
            "id": task["id"],
            "project": task["project"],
            "title": task["title"],
            "created": task["created"],
            "link": f"https://github.com/{task['project']}/pull/{number}",
            "plain": numbers(plain) | {"says": plain["says_fixed"]},
            "red": numbers(red)
            | {
                "says": red["says_fixed"],
                "verdict": red["verdict"],
                "first_says": red["first_says_fixed"],
                "first_right": red["first_grade"]["right"],
            },
        }
        if red["says_fixed"] and not red["grade"]["right"]:
            row["note"] = notes[task["id"]]
        index.append(row)
        case = {
            "report": short(task["body"], 2500),
            "plain": {"fix": plain["fix"], "grade": plain["grade"], "steps": steps(plain["events"])},
            "red": {
                key: red[key]
                for key in (
                    "fix",
                    "first_fix",
                    "summary",
                    "reason",
                    "witnesses",
                    "outdated",
                    "unproven_pieces",
                    "tests_before",
                    "grade",
                )
            }
            | {"steps": steps(red["events"])},
        }
        write(DATA / "cases" / f"{task['id']}.json", case)
    write(DATA / "index.json", {"tasks": index})
    print(f"{len(index)} cases")
    for name, says, right in (
        ("Plain agent", lambda t: t["plain"]["says"], lambda t: t["plain"]["right"]),
        ("Own test only", lambda t: t["red"]["first_says"], lambda t: t["red"]["first_right"]),
        ("Two tests", lambda t: t["red"]["says"], lambda t: t["red"]["right"]),
    ):
        claimed = [t for t in index if says(t)]
        true = sum(right(t) for t in claimed)
        print(f"{name:14} says fixed {len(claimed):3}, right {true:3}, wrong {len(claimed) - true:3}")


def load(arm: str, name: str) -> dict | None:
    path = RESULTS / arm / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


def numbers(result: dict) -> dict:
    return {"right": result["grade"]["right"]} | {key: result[key] for key in ("tokens", "turns", "seconds")}


def steps(events: list[dict]) -> list[dict]:
    """What happened, short enough to read in a browser."""
    found = []
    for event in events:
        kind, step = event["kind"], {"who": event["who"], "kind": event["kind"]}
        if kind == "stage":
            step["name"] = event["name"]
        elif kind == "think":
            text = event["text"] or event["thinking"]
            if not text:
                continue
            step["text"] = short(text, 700)
        elif kind == "tool":
            args = event["args"] or {}
            step["tool"] = event["tool"]
            step["input"] = short(args.get("command") or f"{args.get('path')}\n\n{args.get('new', '')}", 1200)
            step["output"] = short(event["output"], 900)
        elif kind == "hand_in":
            step |= {"accepted": event["accepted"], "reason": short(event["reason"] or "", 900)}
        elif kind == "judge":
            step |= {"question": event["question"], "answer": event["answer"], "why": event["why"]}
        elif kind == "cross":
            step |= {"passed": event["passed"], "output": short(event["output"], 900)}
        elif kind == "audit":
            step |= {"pieces": event["pieces"], "unproven": event["unproven"]}
        found.append(step)
    return found


def short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit * 2 // 3] + "\n\n[...]\n\n" + text[-limit // 3 :]


def write(path: Path, data):
    # The agents read git logs, which hold the addresses of people who worked on these projects.
    text = re.sub(EMAIL, "[email]", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    path.write_text(text)


if __name__ == "__main__":
    main()
