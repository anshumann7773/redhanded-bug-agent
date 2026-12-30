# What I learned from the cases

Version 1 of Redhanded was careful and gave up too easily. In the first round it left six bugs unsolved that a plain
agent with the same model repaired. Reading those cases step by step showed three reasons, and none of them was that
the proof is too strict.

## An agent needs a way to admit that its own test is wrong

In version 1 the test was final once it had been accepted. Sometimes the agent understood the bug properly only while
fixing it, and then saw that its test asked for the wrong thing. It had a good fix and a test that no good fix could
pass, and no way out.

Now it may hand in a corrected test together with the fix. That sounds like a loophole, because the easiest way to
pass a test is to weaken it. So the corrected test goes through the same examination as the first one: it has to fail
twice on the untouched code, and a reviewer has to agree that it shows the reported bug.

## A fixed split of the work wastes it

Version 1 had 35 turns for the test and 35 for the fix. A bug that is hard to catch is often easy to fix, and the other
way round. Now both share 70 turns, and catching may use at most two thirds of them.

## A small model forgets to hand in its work

Some runs ended with a finished test in the folder that was never handed in. The model kept trying out possible fixes,
although it was only asked for the test. Two changes helped: the instructions now say plainly that the fix comes later,
and in the last turns the only tool left is the one that hands the work in.

## The model must never be the one who decides

The agent can't end a stage by saying that it is done. It hands in its work, and normal code runs the tests in a new
container. One mistake of mine shows why the details matter: when the reviewing model gave no clear answer three times,
the code counted that as a yes. No answer is now a no.

## Isolation depends on where you run it

Docker doesn't run on Google Colab, and Colab also forbids most of what Docker is made of: namespaces, overlay
folders and bind mounts. The replacement uses what is left. Every box is a copy made of hard links, which takes about
two seconds, and has a user of its own without rights. A filter on system calls refuses network connections.

A box without a network is only half of an honest test. The project's own git history can contain the later fix as
well. At first I dropped such reports. Now the later commits are removed before an agent sees the project, and a check
makes sure that none is left.

## Count what you throw away

During the final run, one worker rejected twelve bug reports in a row, because even the maintainers' own fix failed. I
was about to blame the dataset, but three mistakes of mine were behind most of it:

- Many images start with the wrong Python environment, in which the project isn't installed. No test could run at all.
- Older reports don't say which test files belong to them, so the whole test suite ran into my time limit.
- A pytest plugin crashed at the start, because the sandbox forbids sockets.

After the repair, all rejected reports were checked again. No agent had worked on any of them, so no result changed.

## Check the cases that suit you, too

When the wrong answers were checked one by one, two of the plain agent's fixes had not failed a single test. They were marked
wrong because they "can't be applied". The mistake was mine. The sandbox on Colab leaves out the system folder `dev`,
and it did so for every folder with that name, `docs/dev` in a project included. Those files looked as if the agent had
deleted them. Redhanded was spared by luck, because it keeps only changes to code.

Four results of the plain agent were affected in both rounds, and I graded them again. Two of them had been right all
along (iceberg-python-3295 and scipy-24282). Without that check, this page would claim an advantage that isn't there. An error that makes your own idea look better is the easiest one to miss.

## A test can only prove what somebody wrote down

This is the main result for me. In half of the cases where Redhanded had its proof and was still wrong, the
maintainers' tests ask for something that the report doesn't mention, such as the exact words of a message. The plain
agent failed on the same reports. A second test from the same report can't help there. A question to the person who
wrote the report could, so that is what I would build next.

The other cases are real misses. Two agents with the same model tend to overlook the same thing: for sqlglot, both
tests checked that a query can be read, and neither checked how it is written back. For build, both checked that the
wrong package is refused, and neither that the right one is accepted. And for psd-tools, the fix broke an
old test in a file that Redhanded never ran, because it only runs the eight test files that seem closest.

## Speed was a memory question

The same model on the same T4 wrote 5 tokens a second at first and 45 later. With three conversations at once, part of
the model no longer fitted on the graphics card. And the model comes with an 11.5 GB lookup table, which was read from
the disk again and again until it was kept in memory.
