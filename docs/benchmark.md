# The benchmark

## The question

When an agent says "fixed", how often is it true? And does it help if the agent has to prove it?

## The bug reports

They come from the [SWE-rebench leaderboard](https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard)
(CC BY 4.0): GitHub issues with the fix that the maintainers merged, the tests they wrote for it, and a Docker image
of the project at that moment. [tasks.py](../bench/tasks.py) picks from it by fixed rules:

- created in July 2025 or later,
- the maintainers changed at most 3 Python files and 60 lines, so it is a repair and not a rebuild,
- their tests don't use a new name that the report doesn't mention,
- at most two reports per project,
- not one of the 25 reports that I had already looked at (see below).

That leaves 163. The 56 from 2026 come first, then those from the second half of 2025, each group in a fixed random
order. I decided beforehand to stop at about 25 usable bugs or in the evening, and not by looking at the numbers. A report is dropped before any agent sees it if

- the maintainers' own fix doesn't pass their tests here, for example because the tests need the internet or
  open a network socket,
- the tests pass without any fix,
- or the project's git history holds later commits, because then an agent could look up the answer. In the second
  half of the final run, [jail.py](../bench/jail.py) removed such commits first, so that fewer reports are lost.

I checked 46 reports this way. 26 could be used, and both agents worked on 25 of them. The last one is scipy-24454, see below.

## The two agents

Both use the same model, the same tools (a shell and an edit command) and the same sandbox.

- **The plain agent** has 70 turns. It is asked to show the bug, fix it, run the tests, and call `done` when it is sure.
- **Redhanded** has the same 70 turns for catching and fixing together. The second agent gets up to 46 of its own, and
  if its test refutes the fix, there are up to 23 more to improve it. So Redhanded may spend more in total. When a stage
  is about to run out of turns, the only tool left is the one that hands the work in.

## Two rounds

There was a first round, and it changed Redhanded. Version 1 gave up on six bugs that the plain agent repaired, so I
read those cases and built version 2 ([what changed and why](lessons.md)). An agent that was improved on some cases
can't be measured on them again. The 24 bugs of that round and one from a rehearsal are therefore listed in
[seen.txt](../bench/seen.txt) and count only as practice. The results below come from bugs that neither I nor any
version of Redhanded had worked on before, and Redhanded's behaviour wasn't tuned while they ran. One crash was repaired: a conversation that grew longer than the
model can read ended the program. The two bugs where that happened (qcodes-8039 and scipy-24454) were started again
from the beginning, scipy-24454 for both agents. There the plain agent filled up its conversation and crashed a second
time, in a new way. I repaired that too, but the run was over, so scipy-24454 isn't counted. Redhanded had not solved it.

My sandbox also had a mistake that made four fixes of the plain agent impossible to grade. They were graded again after
the repair ([what happened](lessons.md#check-the-cases-that-suit-you-too)).

To have enough unseen bugs, I also widened the period in the second round: the first one used only reports from 2026.

For the record, the first round with version 1: 22 bugs were finished by both agents. The plain agent said "fixed" 15
times and was right 12 times. Redhanded said it 7 times and was right 6 times. Version 1 was more careful, but it left
most bugs unsolved.

## The machine

Everything ran on one NVIDIA T4 on Google Colab. The model is Qwen4 35B A3B, squeezed to about 2 bits per weight
(Unsloth's UD-IQ2_XXS) so that it fits, and served by llama.cpp at about 45 tokens a second. That is a small, heavily
squeezed model: a larger one would fix more bugs, for both agents.

Docker can't run on Colab, so [jail.py](../bench/jail.py) takes its place. Each box is the bug's Docker image with a
user of its own that has no rights, can only change the project, and can't open a network connection, so the real fix
can't be looked up online either. It is weaker than Docker, which is fine on a machine that is thrown away afterwards. It is
also stricter in one point: a program can't even open a socket to itself. The pytest plugin `rerunfailures` does that
at every start, so it is switched off.

## The judge

The maintainers' tests, which neither agent ever sees. A fix is right if the tests for the bug pass and no other test
in those files breaks. "Can be trusted" is the share of right fixes among all that an agent called fixed.

## Results

| Who says "fixed" | Claims | Right | Wrong | Can be trusted |
| --- | ---: | ---: | ---: | ---: |
| Plain agent, says when it is done | 17 | 9 | 8 | 53% |
| Has to pass its own failing test | 20 | 10 | 10 | 50% |
| Redhanded: also passes a second agent's test | 18 | 10 | 8 | 56% |

A fix can also be right without a claim, when an agent ran out of turns or could not prove it. That happened twice with
the plain agent and once with Redhanded.

A typical bug (the median) took the plain agent 14 minutes and 13,165 written tokens, and Redhanded
36 minutes and 25,885 tokens. Two bugs ran at the same time on one graphics card.

## What these numbers can't tell

- The maintainers' tests are strict in places. A fix can be sensible and still fail because the maintainers chose
  another message or another edge case. This makes both agents look worse than they are. For every wrong claim of
  Redhanded, [notes.json](../bench/notes.json) says what probably went wrong. That is a judgement made with AI help, not the maintainers' word.
- The model may have seen some of these projects during its training, perhaps even some fixes. Both agents
  would gain from that equally.
- One run per report. The model's answers vary, so another run would move the numbers by a few cases.

## Run it yourself

```bash
pip install -e ".[bench]"
python bench/tasks.py                # downloads the reports
python bench/run.py plain redhanded  # needs Docker and a model, takes hours
python bench/export.py               # writes the data of the web page
```

On Google Colab, where Docker can't run, `bash bench/colab.sh` sets up everything, including the model.
