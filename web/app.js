const page = document.getElementById("page");
const get = (path) => fetch(path).then((answer) => (answer.ok ? answer.json() : Promise.reject(new Error(`${path}: ${answer.status}`))));

let tasks = [];
let filter = "all";

// Everything here comes from GitHub issues and from a model, so it is escaped before it goes into the page.
const safe = (text) => String(text ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const named = (title) => safe(title).replace(/`([^`]+)`/g, "<code>$1</code>");
const count = (list, test) => list.filter(test).length;
const times = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const thousands = (n) => Math.round(n).toLocaleString("en");
const middle = (numbers) => [...numbers].sort((a, b) => a - b)[Math.floor(numbers.length / 2)];

const truth = (agent) => (agent.says ? (agent.right ? "true" : "false") : "none");
const meaning = { true: "Said fixed, and it was", false: "Said fixed, but it wasn't", none: "Said it couldn't fix it" };

function diff(text) {
  const kind = (line) =>
    /^(diff|index|---|\+\+\+|@@|new file)/.test(line) ? "where" : line[0] === "+" ? "add" : line[0] === "-" ? "cut" : "";
  const lines = text.trimEnd().split("\n").filter((line) => !/^(index |diff --git|--- )/.test(line));
  return `<pre tabindex="0">${lines.map((line) => `<span class="${kind(line)}">${safe(line.replace(/^\+\+\+ b\//, ""))}</span>`).join("")}</pre>`;
}
const box = (text, kind = "") => `<pre tabindex="0" class="${kind}">${safe(text)}</pre>`;
const mark = (kind, text) => `<span class="mark ${kind}">${text}</span>`;

/* The front page */

function squares(agent) {
  const order = { true: 0, false: 1, none: 2 };
  const sorted = [...tasks].sort((a, b) => order[truth(a[agent])] - order[truth(b[agent])]);
  return `<ul class="squares">${sorted
    .map((t) => {
      const label = `${t.project}: ${t.title}. ${meaning[truth(t[agent])]}.`;
      return `<li><a href="#case/${safe(t.id)}" data-id="${safe(t.id)}" class="${truth(t[agent])}" aria-label="${safe(label)}"></a></li>`;
    })
    .join("")}</ul>`;
}

function claim(agent) {
  const says = count(tasks, (t) => t[agent].says);
  const wrong = count(tasks, (t) => truth(t[agent]) === "false");
  return `says "fixed" ${times(says, "time")}. ${wrong ? `<b>${times(wrong, "time")} it isn't.</b>` : "It is, every time."}`;
}

function rows() {
  const kept = {
    all: () => true,
    saved: (t) => truth(t.plain) === "false" && truth(t.red) !== "false",
    wrong: (t) => truth(t.red) === "false",
    missed: (t) => t.plain.right && !t.red.says,
    solved: (t) => t.red.says && t.red.right,
  }[filter];
  return tasks
    .filter(kept)
    .map(
      (t) => `<tr>
        <td><a href="#case/${safe(t.id)}">${named(t.title)}</a><small>${safe(t.project)}, ${safe(t.created)}</small></td>
        <td>${mark(truth(t.plain), { true: "Right", false: "Wrong", none: "No claim" }[truth(t.plain)])}</td>
        <td>${mark(truth(t.red), { true: "Right", false: "Wrong", none: "No claim" }[truth(t.red)])}</td>
        <td class="n">${Math.max(1, Math.round(t.red.seconds / 60))} min</td>
      </tr>`,
    )
    .join("");
}

function compare() {
  const stages = [
    ["Plain agent, says when it is done", tasks.map((t) => [t.plain.says, t.plain.right])],
    ["Has to pass its own failing test", tasks.map((t) => [t.red.first_says, t.red.first_right])],
    ["Redhanded: also passes a second agent's test", tasks.map((t) => [t.red.says, t.red.right])],
  ];
  return stages
    .map(([name, results]) => {
      const claimed = results.filter(([says]) => says);
      const right = claimed.filter(([, ok]) => ok).length;
      const share = claimed.length ? Math.round((100 * right) / claimed.length) : 0;
      return `<tr><td>${name}</td><td class="n">${claimed.length}</td><td class="n">${right}</td><td class="n">${claimed.length - right}</td><td class="n"><b>${share}%</b></td></tr>`;
    })
    .join("");
}

function reasons() {
  const wrong = tasks.filter((t) => t.note);
  const unsaid = count(wrong, (t) => t.note.kind === "unsaid");
  return `In ${unsaid} of ${wrong.length}, the maintainers' test asks for something that the report never mentions. No test written from the report can find that.`;
}

function misses() {
  const wrong = tasks.filter((t) => t.note).sort((a, b) => b.note.kind.localeCompare(a.note.kind));
  return `<dl class="misses">${wrong
    .map(
      (t) => `<div><dt><a href="#case/${safe(t.id)}">${safe(t.project.split("/")[1])}</a>${mark(t.note.kind === "unsaid" ? "unsure" : "false", t.note.kind === "unsaid" ? "Not in the report" : "Missed")}</dt><dd>${safe(t.note.text)}</dd></div>`,
    )
    .join("")}</dl>`;
}

function front() {
  document.title = "Redhanded: a bug-fixing agent that has to prove it";
  const cost = (agent, key) => middle(tasks.map((t) => t[agent][key]));
  page.innerHTML = `
    <h1>It has to catch the bug before it may fix it</h1>
    <p class="lead">AI agents that repair code like to say "fixed". Redhanded may say it only with proof: a test that failed
      before and passes now, and a second test by an agent that never saw the fix. Both agents below use the same model on
      the same ${tasks.length} real bug reports. The maintainers' own tests decide who was right.</p>
    <div class="versus">
      <div><h3>A plain agent ${claim("plain")}</h3>${squares("plain")}</div>
      <div><h3>Redhanded ${claim("red")}</h3>${squares("red")}</div>
    </div>
    <p class="hover-title" aria-hidden="true">Each square is one bug report. Open one to see everything both agents did.</p>
    <ul class="key"><li><i class="true"></i>Says fixed, and it is</li><li><i class="false"></i>Says fixed, but it isn't</li><li><i></i>Says it couldn't fix it</li></ul>

    <section>
      <h2>What the proof changes</h2>
      <div class="wide"><table>
        <tr><th>Who says "fixed"</th><th class="n">Claims</th><th class="n">Right</th><th class="n">Wrong</th><th class="n">Can be trusted</th></tr>
        ${compare()}
      </table></div>
      <p style="margin-top:20px">Not much, so far. The shares are nearly the same, and with ${tasks.length} bugs a gap this small means nothing. What the proof gives is something to check.
        It has a price: Redhanded writes ${thousands(cost("red", "tokens"))} tokens for a typical bug, the plain agent ${thousands(cost("plain", "tokens"))}.</p>
    </section>

    <section>
      <h2>Why two tests were not always enough</h2>
      <p>Every case where Redhanded had its proof and the maintainers' tests still said no was gone through, with AI help. ${reasons()}</p>
      ${misses()}
    </section>

    <section id="how">
      <h2>How it works</h2>
      <ol class="way">
        <li><div><h3>Catch</h3></div><div><p>The agent reads the report and the code, and writes a test. The test counts only if it fails on an untouched copy of the project, twice, and because of this bug.</p></div></li>
        <li><div><h3>Fix</h3></div><div><p>It repairs the code. Its test has to pass, and every test nearby that passed before has to pass still. Changes to tests don't count as a fix.</p></div></li>
        <li><div><h3>Cross-examine</h3></div><div><p>A second agent gets the same report and nothing else. It catches the bug in its own way. If the fix fails that test, it goes back to be repaired.</p></div></li>
        <li><div><h3>Audit</h3></div><div><p>Each piece of the fix is taken out once. When all tests still pass without it, the report says that nothing proves this piece.</p></div></li>
      </ol>
      <p class="quiet" style="margin-top:22px">The model never decides that it is done. Normal code runs the tests, each time in a new container without a network.</p>
    </section>

    <section id="cases">
      <h2>All ${tasks.length} cases</h2>
      <div class="filters" role="group" aria-label="Filter">${[
        ["all", "All"],
        ["solved", "Solved with proof"],
        ["saved", "Wrong claims avoided"],
        ["wrong", "Where Redhanded was wrong"],
        ["missed", "Where the plain agent did better"],
      ]
        .map(([key, name]) => `<button data-filter="${key}" aria-pressed="${filter === key}">${name}</button>`)
        .join("")}</div>
      <div class="wide"><table class="list"><thead><tr><th>Bug report</th><th>Plain agent</th><th>Redhanded</th><th class="n">Time</th></tr></thead><tbody id="rows">${rows()}</tbody></table></div>
    </section>`;

  const title = page.querySelector(".hover-title");
  const resting = title.textContent;
  for (const link of page.querySelectorAll(".squares a")) {
    const same = page.querySelectorAll(`.squares a[data-id="${CSS.escape(link.dataset.id)}"]`);
    const show = (on) => {
      same.forEach((other) => other.classList.toggle("same", on));
      title.textContent = on ? link.getAttribute("aria-label") : resting;
    };
    link.addEventListener("pointerenter", () => show(true));
    link.addEventListener("pointerleave", () => show(false));
    link.addEventListener("focus", () => show(true));
    link.addEventListener("blur", () => show(false));
  }
  page.querySelector(".filters").addEventListener("click", (event) => {
    const chosen = event.target.dataset.filter;
    if (!chosen) return;
    filter = chosen;
    page.querySelectorAll("[data-filter]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.filter === filter));
    document.getElementById("rows").innerHTML = rows() || `<tr><td colspan="4">No case fits.</td></tr>`;
  });
}

/* One case */

function hidden(grade, agent) {
  if (!agent.says && !agent.right) return "";
  if (grade.right) return "The maintainers' tests pass.";
  const red = grade.still_red?.length ?? 0;
  const broken = grade.broken?.length ?? 0;
  const many = (n) => (n === 10 ? "at least 10" : n);
  return `Of the maintainers' tests, ${[red && `${many(red)} for this bug still fail${red === 1 ? "s" : ""}`, broken && `${many(broken)} for other behaviour broke`].filter(Boolean).join(" and ")}.`;
}

function outcome(name, agent, grade, extra = "") {
  const head = agent.says ? `Says fixed. ${agent.right ? "It is." : "It isn't."}` : "Doesn't claim a fix";
  const secret = !agent.says && agent.right ? "Its fix was right, but it couldn't prove it." : hidden(grade, agent);
  return `<div class="${truth(agent)}"><h3>${name}: ${head}</h3>${extra ? `<p>${safe(extra)}</p>` : ""}<p>${secret}</p>
    <p class="quiet">${times(agent.turns, "turn")}, ${thousands(agent.tokens)} tokens written, ${Math.max(1, Math.round(agent.seconds / 60))} min</p></div>`;
}

function way(red) {
  const [first, second] = red.witnesses;
  if (!first) return "";
  const parts = [
    `<li><div><h3>Catch</h3><p>${safe(first.shows)}</p></div><div><p class="caption">${safe(first.path)}</p>${box(first.code)}<p class="caption">On the original code:</p>${box(first.failure, "failed")}</div></li>`,
  ];
  if (red.fix) {
    parts.push(
      `<li><div><h3>Fix</h3><p>${safe(red.summary)}</p><p class="quiet">${times(red.tests_before, "existing test")} nearby still pass.</p>${
        red.outdated.length ? `<p>${times(red.outdated.length, "old test")} expected the bug and would have to change.</p>` : ""
      }</div><div>${diff(red.fix)}</div></li>`,
    );
    if (second) {
      const changed = red.first_fix !== red.fix;
      const cross = red.steps.find((s) => s.kind === "cross");
      const text = cross?.passed
        ? "A second agent wrote this test without seeing the fix. The fix passes it."
        : changed
          ? "A second agent wrote this test without seeing the fix. The first fix failed it and was improved."
          : "A second agent wrote this test without seeing the fix. The fix doesn't pass it, so nothing is claimed.";
      parts.push(
        `<li><div><h3>Cross-examine</h3><p>${text}</p></div><div><p class="caption">${safe(second.path)}</p>${box(second.code)}${
          changed ? `<p class="caption">The first fix, before this test:</p>${diff(red.first_fix)}` : ""
        }</div></li>`,
      );
    } else {
      parts.push(`<li><div><h3>Cross-examine</h3></div><div><p>The second agent could not catch the bug, so nothing confirms the fix.</p></div></li>`);
    }
    parts.push(
      `<li><div><h3>Audit</h3></div><div>${
        red.unproven_pieces.length
          ? `<p>The tests also pass without ${red.unproven_pieces.length === 1 ? "this piece" : "these pieces"} of the fix:</p>${red.unproven_pieces.map(diff).join("")}`
          : "<p>The tests need every piece of the fix.</p>"
      }</div></li>`,
    );
  }
  return `<ol class="way">${parts.join("")}</ol>`;
}

function step(s) {
  if (s.kind === "stage") {
    const name = { catch: "Catch the bug", fix: "Fix it" }[s.name] ?? s.name;
    return `<li class="stage">${s.who === "second" ? "Second agent: catch the bug" : name}</li>`;
  }
  if (s.kind === "think") return `<li class="said">${safe(s.text)}</li>`;
  if (s.kind === "tool") {
    const [head, ...rest] = s.input.split("\n");
    return `<li><details><summary>${safe(s.tool === "edit" ? `edit ${head}` : head)}</summary>${rest.join("").trim() ? box(s.input) : ""}${box(s.output)}</details></li>`;
  }
  if (s.kind === "hand_in") return `<li class="check">${s.accepted ? mark("true", "Accepted") : `${mark("false", "Sent back")}${box(s.reason)}`}</li>`;
  if (s.kind === "judge") return `<li class="check">${mark(s.answer ? "true" : "unsure", `Reviewer: ${s.answer ? "yes" : "no"}`)} ${safe(s.question)} <span class="quiet">${safe(s.why)}</span></li>`;
  if (s.kind === "cross") return `<li class="check">${s.passed ? mark("true", "The fix passes the second test") : `${mark("false", "The fix fails the second test")}${box(s.output)}`}</li>`;
  return "";
}

async function one(id) {
  const task = tasks.find((t) => t.id === id);
  if (!task) return void (page.innerHTML = `<a class="back" href="#">Back to all cases</a><p class="wait">There is no case with this name.</p>`);
  const data = await get(`data/cases/${encodeURIComponent(id)}.json`);
  document.title = `${task.title} | Redhanded`;
  page.innerHTML = `<div class="case">
    <a class="back" href="#cases">Back to all cases</a>
    <h1>${named(task.title)}</h1>
    <p class="quiet">${safe(task.project)}, ${safe(task.created)}. <a href="${safe(task.link)}">The maintainers' own fix</a></p>
    <div class="outcome">${outcome("Plain agent", task.plain, data.plain.grade)}${outcome("Redhanded", task.red, data.red.grade, data.red.reason)}</div>
    ${task.note ? `<p class="note"><b>Why the proof wasn't enough:</b> ${safe(task.note.text)}</p>` : ""}
    <section><h2>The report</h2><pre class="report" tabindex="0">${safe(data.report)}</pre></section>
    <section><h2>How Redhanded handled it</h2>${way(data.red) || `<p>${safe(data.red.reason)}</p>`}</section>
    <section><h2>The plain agent's fix</h2>${data.plain.fix ? diff(data.plain.fix) : "<p>It changed no source file.</p>"}</section>
    <section><h2>Every step</h2>
      <div class="tabs" role="tablist"><button role="tab" data-steps="red" aria-selected="true">Redhanded</button><button role="tab" data-steps="plain" aria-selected="false">Plain agent</button></div>
      <ol class="steps">${data.red.steps.map(step).join("")}</ol></section></div>`;
  page.querySelector(".tabs").addEventListener("click", (event) => {
    const chosen = event.target.dataset.steps;
    if (!chosen) return;
    page.querySelectorAll("[data-steps]").forEach((b) => b.setAttribute("aria-selected", b === event.target));
    page.querySelector(".steps").innerHTML = data[chosen].steps.map(step).join("");
  });
}

async function route() {
  const place = decodeURIComponent(location.hash.slice(1));
  if (place.startsWith("case/")) {
    await one(place.slice(5));
    scrollTo({ top: 0, behavior: "instant" });
  } else {
    if (!page.querySelector(".versus")) front();
    if (place) document.getElementById(place)?.scrollIntoView();
    else scrollTo({ top: 0, behavior: "instant" });
  }
}

try {
  ({ tasks } = await get("data/index.json"));
  addEventListener("hashchange", route);
  await route();
} catch (error) {
  page.innerHTML = `<p class="wait">The cases could not be loaded (${safe(error.message)}). Reload the page to try again.</p>`;
}
