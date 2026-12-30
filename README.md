<img src="web/icon.svg" width="72" alt="">

# Redhanded

A bug-fixing agent that must catch a bug before it may fix it.

Give it a GitHub issue. It writes a test that fails because of the bug, repairs the code, and then has to convince a
second agent that never saw the repair. Only then does it say "fixed" and open a pull request with the proof.
If an old test demands the bug itself, the pull request names it, so that a person can decide.

**[See every case it worked on](https://anshumann7773.github.io/redhanded-bug-agent/)**

![The front page: one square for each bug report, for a plain agent and for Redhanded](docs/page.png)

## Why

An AI agent that repairs code nearly always ends with "I fixed it". Somebody still has to find out if that is true.
So I built an agent that isn't allowed to say it without evidence, and measured whether that helps, with one model and
25 real bug reports.

| Who says "fixed" | Claims | Right | Wrong | Can be trusted |
| --- | ---: | ---: | ---: | ---: |
| Plain agent, says when it is done | 17 | 9 | 8 | 53% |
| Has to pass its own failing test | 20 | 10 | 10 | 50% |
| Redhanded: also passes a second agent's test | 18 | 10 | 8 | 56% |

The honest answer: so far, not much. The share of true claims is nearly the same, and with 25 bugs a gap this small means
nothing. What the proof does give is something to check: every claim comes with two tests that failed before and pass now.

The reason is more interesting than the score. Every case where Redhanded had its proof and was still wrong was gone through, with AI help. In
4 of 8, the maintainers' tests ask for something that the bug report never mentions, so no test written from the report
could have caught it. The others are real misses, and [each one is explained](https://anshumann7773.github.io/redhanded-bug-agent/).

## How it works

| Step | What happens | When it counts |
| --- | --- | --- |
| Catch | The agent reads the report and writes a test | The test fails twice on an untouched copy, because of this bug |
| Fix | It repairs the code. If its test turns out to be wrong, the corrected one is examined again | Its test passes, and the tests nearby that passed before still do |
| Cross-examine | A second agent catches the bug again, from the report alone | The fix passes that test too |
| Audit | Every piece of the fix is taken out once | Pieces that no test needs are listed in the pull request |

![One case: the second test found a mistake in the first fix](docs/case.png)

The model never decides that it is done. It hands its work in, and normal code runs the tests in a new container. What
the code refuses goes back to the model with the reason. There is no agent framework: the loop is about 60 lines in
[agent.py](redhanded/agent.py), and the four steps are in [case.py](redhanded/case.py).

The commands come from a language model, so they run in a Docker container without a network, without rights and
without any file of yours.

## Try it

You need Docker, Python 3.11 or newer, and a model. Any server that speaks the OpenAI chat format works, for example
Ollama on your own computer.

```bash
pip install git+https://github.com/anshumann7773/redhanded-bug-agent

export REDHANDED_URL=http://localhost:11434/v1   # Ollama
export REDHANDED_MODEL=qwen3.5:9b

redhanded fix owner/name#12              # fix an issue on GitHub
redhanded fix . --report bug.md          # fix a bug in a local project
redhanded hunt . --where src/parser.py   # look for a bug that nobody reported
redhanded watch owner/name               # wait for new issues labelled "bug"
```

With `--pull-request` and a `GITHUB_TOKEN`, a proven fix becomes a draft pull request. Without it, nothing leaves your
computer. If a project needs a special setup, put it in `.redhanded.toml`:

```toml
python = "3.12"
install = "pip install -e '.[test]'"
pytest = "python -m pytest"
```

## Limits

- Python projects with pytest only.
- Two tests can miss the same thing, and no test finds what the report doesn't say. The page explains every case where
  Redhanded was wrong.
- It runs only the eight existing test files that seem closest to the change, not the whole suite. In one case the fix
  broke a test in another file.
- It writes about twice as much as a plain agent for each bug, and takes about two and a half times as long.

## More

- [How the benchmark works, and all numbers](docs/benchmark.md)
- [What I learned from the cases](docs/lessons.md)

Built with help from AI tools.
