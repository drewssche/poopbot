const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync("web/live/recap.js", "utf8");
const settle = () => new Promise((resolve) => setImmediate(resolve));

async function boot({ start = "r2026_example", empty = false, answers = true } = {}) {
  const estimate = {
    grams: 150,
    water: 6,
    reference: 0.1,
    image: "data:image/png;base64,YQ==",
    animal: "≈ 1,5 песчанки",
  };
  const data = {
    year: 2026,
    mode: "group",
    total: empty ? 0 : 1,
    active: 1,
    days: 1,
    people: 1,
    start: "2026-12-30",
    end: "2026-12-30",
    average: 1,
    months: [1],
    holidays: [],
    leaders: [{ ...estimate, name: "<b>test</b>", count: 1 }],
    streak: { length: 1, start: "2026-12-30", end: "2026-12-30" },
    peak: { date: "2026-12-30", count: 1 },
    weekday: { count: 1, index: 2 },
    estimate,
    kinds: [0, Number(answers), 0, 0],
    feelings: [0, 0, 0],
  };
  const state = { reads: 0, shared: [], events: {} };
  const elements = new Map();
  const elem = (key) => {
    if (!elements.has(key))
      elements.set(key, {
        classList: { toggle() {}, add() {} },
        setAttribute(k, v) {
          this[k] = v;
        },
        addEventListener(k, fn) {
          state.events[k] = fn;
        },
        querySelector: elem,
        querySelectorAll: () => Array.from({ length: answers ? 7 : 6 }, (_, i) => elem("slide" + i)),
      });
    return elements.get(key);
  };
  const document = {
    getElementById: elem,
    body: elem("body"),
    addEventListener(k, v) {
      state.events[k] = v;
    },
  };
  const window = {
    location: { search: "" },
    Telegram: {
      WebApp: {
        initData: "start_param=" + start,
        openTelegramLink: (url) => state.shared.push(url),
        BackButton: {
          show() {},
          hide() {},
          onClick(fn) {
            state.back = fn;
          },
        },
      },
    },
    PoopLive: {
      async recap() {
        state.reads++;
        return data;
      },
    },
  };
  vm.runInNewContext(source, {
    window,
    document,
    URLSearchParams,
    AbortController,
    setTimeout,
    clearTimeout,
  });
  await settle();
  return { window, state, elem };
}

test("recap handles seven pages locally, isolated from calendar, private details and sharing", async () => {
  const { window, state, elem } = await boot();
  assert.equal(window.PoopRecapActive, true);
  assert.match(elem("app").innerHTML, /&lt;b&gt;test&lt;\/b&gt;/);
  const page = () => elem(".pc-index").textContent;
  assert.equal(page(), "1 / 7");
  elem(".pc-next").onclick();
  assert.equal(page(), "2 / 7");
  state.back();
  assert.equal(page(), "1 / 7");
  state.events.pointerdown({ isPrimary: true, button: 0, clientX: 130, clientY: 30 });
  state.events.pointerup({ isPrimary: true, clientX: 30, clientY: 40 });
  assert.equal(page(), "2 / 7");
  for (let i = 0; i < 5; i++) elem(".pc-next").onclick();
  assert.equal(page(), "7 / 7");
  assert.equal(elem(".pc-share").hidden, false);
  assert.equal(state.shared.length, 0);
  elem(".pc-share").onclick();
  assert.doesNotMatch(decodeURIComponent(state.shared[0]), /startapp|test|r2026_example|Консистенция/);
  elem(".pc-next").onclick();
  assert.equal(page(), "1 / 7");
  assert.equal(state.reads, 1);
});

test("no empty answers page, separate empty year and normal journal launch", async () => {
  const { elem } = await boot({ answers: false });
  assert.equal(elem(".pc-index").textContent, "1 / 6");
  assert.doesNotMatch(elem("app").innerHTML, /Консистенция/);
  assert.match((await boot({ empty: true })).elem("app").innerHTML, /Пока нет отметок/);
  const normal = await boot({ start: "g123_sample" });
  assert.equal(normal.state.reads, 0);
  assert.equal(normal.window.PoopRecapActive, undefined);
});
