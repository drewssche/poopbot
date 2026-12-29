// Only the API trusts the launch. The selector here just chooses the view.
(() => {
  "use strict";
  const tg = window.Telegram?.WebApp;
  const start =
    new URLSearchParams(tg?.initData || "").get("start_param") ||
    new URLSearchParams(window.location.search).get("tgWebAppStartParam");
  if (!start?.startsWith("r")) return;
  window.PoopRecapActive = true;
  const root = document.getElementById("app");
  root.id = "recap";
  root.className = "";
  document.body.classList.add("pc-page");
  const theme = () => document.body.classList.toggle("dark", tg?.colorScheme === "dark");
  theme();
  tg?.onEvent?.("themeChanged", theme);
  tg?.ready?.();
  tg?.expand?.();
  const hero = `<svg class="pc-star" viewBox="0 0 220 200" fill="none" aria-hidden="true">
            <circle cx="112" cy="109" r="81" fill="var(--honey)"/>
            <ellipse cx="110" cy="170" rx="62" ry="7" fill="var(--toast)" opacity=".24"/>
            <path d="M1 98q8 -14 13 -3t14 -2M182 78q8 -14 16 -7t14 -3M159 187q15 -9 19 0" stroke="var(--milk)" stroke-width="4" stroke-linecap="round"/>
            <path d="M27 32l3 13 13 3-13 4-3 13-4-13-13-4 13-3zM185 18l3 9 10 3-10 3-3 9-3-9-9-3 9-3zM196 122l4 13 13 3-13 4-4 13-4-13-13-4 13-3z" fill="var(--gold)"/>
            <path d="M26 155l-6 7M57 15l4 8M167 61l6-7M58 71l8 4M12 119l5 3M179 105l8-3" stroke="var(--milk)" stroke-width="5" stroke-linecap="round"/>
            <path d="M132 16l6-5M210 98l4 1M36 126l6-6M75 189l-8 3" stroke="var(--sky)" stroke-width="4" stroke-linecap="round"/>
            <g transform="rotate(-6 110 115)">
              <image href="/poopcheck-demo/assets/poop-face.svg" x="47" y="47" width="127" height="123"/>
              <g transform="translate(79 16) rotate(13 32 20)">
                <path d="M0 10l18 12 13-20 13 20 18-12-6 31H6Z" fill="var(--gold)"/>
                <path d="M7 39H55" stroke="#D89117" stroke-width="6" stroke-linecap="round"/>
                <g fill="#F2AE11"><circle cx="1" cy="10" r="4"/><circle cx="31" cy="3" r="4"/><circle cx="61" cy="10" r="4"/></g>
                <path d="M31 18l5 6-5 6-5-6z" fill="#FFF8DC"/>
              </g>
            </g>
          </svg>`;
  const forest = `<svg viewBox="0 0 180 142" aria-hidden="true">
              <circle cx="88" cy="68" r="63" fill="var(--honey)"/>
              <ellipse cx="92" cy="125" rx="73" ry="6" fill="var(--toast)" opacity=".3"/>
              <path d="M150 118Q162 83 151 36M22 115Q17 93 23 72" stroke="var(--toast)" stroke-width="3" fill="none"/>
              <path d="M155 76q-4-22-26-30 5 23 26 30m-1-12q23-15 21-35-15 7-21 35m-1-17q-3-17-21-28 0 18 21 28M20 99Q6 88 5 65q20 14 15 34M153 95q18-9 25-31-22 10-25 31" fill="var(--toast)"/>
              <path d="M48 12l4 11 11 4-11 4-4 11-4-11-11-4 11-4zM105 4l2 6 6 2-6 2-2 6-2-6-6-2 6-2z" fill="var(--gold)"/>
            </svg>`;

  const months = "Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь".split(
    " ",
  );
  const short = "янв фев мар апр май июн июл авг сен окт ноя дек".split(" ");
  const weekdays = "Понедельник Вторник Среда Четверг Пятница Суббота Воскресенье".split(" ");
  const plural = new Intl.PluralRules("ru");
  function word(n, one, few, many) {
    return { one, few, many }[plural.select(n)] || many;
  }
  const marks = (n) => (Number.isInteger(n) ? word(n, "отметка", "отметки", "отметок") : "отметки");
  const days = (n) => word(n, "день", "дня", "дней");
  const number = (n) => n.toLocaleString("ru-RU", { maximumFractionDigits: 2 });
  const mass = (grams) => (grams < 1000 ? `${grams} г` : `${number(grams / 1000)} кг`);
  const stamp = (iso) => new Date(iso + "T00:00:00Z");
  const fmtDate = (iso) =>
    stamp(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "long", timeZone: "UTC" });
  const range = (a, b) => (a === b ? fmtDate(a) : `${fmtDate(a)} — ${fmtDate(b)}`);
  const esc = (s) =>
    String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  const logo = '<div class="pc-logo"><img src="/poopcheck-demo/assets/logo.svg" alt="PoopCheck"></div>';
  const head = (title, sub) => `<div><h2>${title}</h2><p>${sub}</p></div>`;
  const beam = (pct) =>
    `<div class="pc-beam"><i class="${pct ? "" : "empty"}" style="width:${pct}%"></i></div>`;
  const stat = (value, label, cls = "") =>
    `<div class="pc-stat ${cls}"><strong>${value}</strong><span>${label}</span></div>`;
  const sum = (values) => values.reduce((a, b) => a + b, 0);

  function cover(d) {
    const group = d.mode === "group";
    const title = group ? "Наш год в чате" : d.mode === "mine" ? "Твой год в чате" : "Твой год";
    const first = group
      ? stat(d.people, word(d.people, "участник", "участника", "участников"))
      : stat(d.streak.length, word(d.streak.length, "день", "дня", "дней") + " подряд");
    const n = String(d.total);
    return (
      head(title, `${range(d.start, d.end)} ${d.year}`) +
      `<div class="pc-hero"><div class="pc-lead"><strong style="--size:${72 / n.length}cqi">${n}</strong>
         <b>${marks(d.total)}</b></div>${hero}</div>
       <div class="pc-pair">${first}${stat(`${d.active} <small>из ${d.days}</small>`, "Дни с отметками")}</div>`
    );
  }

  function rhythm(d) {
    const start = stamp(d.start).getUTCMonth();
    const peak = Math.max(...d.months);
    const best = d.months.indexOf(peak);
    const title =
      d.months.length === 1
        ? months[start]
        : d.months.lastIndexOf(peak) !== best
          ? "Ритм по месяцам"
          : months[start + best] + " впереди";
    const summary =
      d.months.length === 1
        ? `${peak} ${marks(peak)} за ${d.days} ${days(d.days)}`
        : `Рекорд месяца — ${peak} ${marks(peak)}`;
    const labels = d.months.map((v, i) => `${months[start + i]} — ${v}`).join(", ");
    const compressed = peak >= 1000 && d.months.length >= 8;
    const bars = d.months.map(
      (n, i) => `<div class="pc-month ${n === peak ? "best" : ""}">
      <b>${n}</b><i style="--val:${n / peak}"></i><span>${short[start + i]}</span></div>`,
    );
    return (
      head(title, summary) +
      `<div class="pc-chart ${compressed ? "compact" : ""}" style="--months:${bars.length}" aria-label="${labels}" role="img">${bars.join("")}</div>
         <div class="pc-note"><strong>${number(d.average)}</strong>
         <div><b>${marks(d.average)} в день</b><p>В среднем с ${fmtDate(d.start)}</p></div></div>`
    );
  }

  function ranking(d) {
    const title = d.mode === "group" ? "Кто тащил чат" : "Самые активные дни";
    return (
      head(title, "Топ по отметкам и примерная масса") +
      '<div class="pc-ranking">' +
      d.leaders
        .map(
          (u, i) => `<div class="pc-runner">
       <span class="pc-place">${i + 1}</span>
       <div><div class="pc-line"><b dir="auto">${u.date ? fmtDate(u.date) : esc(u.name)}</b><strong>${u.count}</strong></div>
          ${beam((100 * u.count) / d.leaders[0].count)}
          <div class="pc-eq"><img alt="" src="${esc(u.image)}">${mass(u.grams)} ${esc(u.animal)}</div>
       </div></div>`,
        )
        .join("") +
      "</div>"
    );
  }

  function series(d) {
    const s = d.streak,
      n = s.length;
    const cols = Math.min(n, Math.max(8, Math.ceil(Math.sqrt(n * 2.6))));
    return (
      head("Ни дня без дела", "Самая длинная серия" + (s.name ? " · " + esc(s.name) : "")) +
      `<div class="pc-record"><strong>${n}</strong><div>
          <b>${days(n)} подряд</b><p>${range(s.start, s.end)}</p></div></div>
          <div class="pc-stamps" role="img" aria-label="${n} ${days(n)} подряд" style="--cols:${cols};gap:${Math.min(1.18, 15 / cols)}cqi">
          ${"<i></i>".repeat(n)}</div>`
    );
  }

  function responses(d) {
    function list(title, labels, counts) {
      const total = sum(counts);
      if (!total) return "";
      return (
        `<div><h3>${title} · ${total}</h3>` +
        counts
          .map(
            (n, i) => `<div class="pc-response ${n === Math.max(...counts) ? "pc-top" : ""}">
          <span>${labels[i]}</span>${beam((100 * n) / total)}<b>${n}</b></div>`,
          )
          .join("") +
        "</div>"
      );
    }
    const kinds = list("Консистенция", ["Жёстко", "Норма", "Мягко", "Водичка"], d.kinds);
    const moods = list("Самочувствие", ["Прекрасно", "Сойдёт", "Ужасно"], d.feelings);
    if (!kinds && !moods) return null;
    return (
      head("Как всё прошло", "Ответы на уточняющие вопросы") +
      `<div class="pc-lists">${kinds}${moods}</div>`
    );
  }

  function records(d) {
    const peak = stamp(d.peak.date),
      n = d.peak.count;
    const row = (title, label, count) =>
      `<div><p>${title}</p><b>${label}</b><strong>${count} ${marks(count)}</strong></div>`;
    const day = (peak.getUTCDay() + 6) % 7;
    const verb = ["выдался", "выдался", "выдалась", "выдался", "выдалась", "выдалась", "выдалось"][day];
    return (
      head(weekdays[day] + " " + verb, "Самый бурный день года") +
      `<div class="pc-record-day">
          <div class="pc-calendar"><b>${months[peak.getUTCMonth()]}</b><strong>${peak.getUTCDate()}</strong></div>
          <div style="--size:${58 / String(n).length}cqi"><strong>${n}</strong><b>${marks(n)} за день</b></div>
        </div>
        <div class="pc-dates">${row("Самый активный день недели", weekdays[d.weekday.index], d.weekday.count)}
        ${d.holidays.map((h) => row(esc(h.label), fmtDate(h.date), h.count)).join("")}</div>`
    );
  }

  function finale(d) {
    const e = d.estimate;
    const parts = e.animal.split(" ");
    const water =
      '<svg viewBox="0 0 24 30" aria-hidden="true"><path fill="var(--sky)" d="M12 0C10 7 1 13 1 19a11 11 0 0 0 22 0C23 13 14 7 12 0Z"/></svg>';
    return (
      head(
        "Весомый вклад",
        d.mode === "group" ? "Этот год вы точно не просрали!" : "Год прошёл с пользой!",
      ) +
      `<div class="pc-panda">
          <div class="pc-forest">${forest}<img alt="" src="${esc(e.image)}"></div>
          <div><strong>${esc(parts.slice(0, 2).join(" "))}</strong><b>${esc(parts.slice(2).join(" "))}</b>
          <p>Ориентир — ${mass(Math.round(e.reference * 1000))}</p></div>
        </div><div><div class="pc-pair">
          ${stat('<i class="pc-smallpoop"></i>' + mass(e.grams), "Общая масса кала")}
          ${stat(water + number(e.water) + " л", "Вода на смыв", "pc-water")}
        </div><p class="pc-fine">Оценка по 150 г и 6 л на отметку</p></div>`
    );
  }

  function showRecap(d) {
    const header = `<header class="pc-heading">${logo}<div class="pc-edition">Рекап ${d.year}</div></header>`;
    if (!d.total) {
      root.innerHTML = `<article class="pc-story">${header}<div class="pc-empty">
        <img alt="" src="/poopcheck-demo/assets/poop-face.svg">
        <h2>Пока нет отметок</h2><p>${d.mode === "mine" ? "За этот год у тебя нет отметок в этом чате." : "Итоги появятся после первой отметки."}</p>
        <nav class="pc-nav"><button class="pc-next" type="button">Вернуться в чат</button></nav></div></article>`;
      root.querySelector("button").onclick = () => tg.close();
      return;
    }
    const slides = [
      ["cover", cover(d)],
      ["months", rhythm(d)],
      ["team", ranking(d)],
      ["series", series(d)],
      ["answers", responses(d)],
      ["peak", records(d)],
      ["final", finale(d)],
    ].filter((pair) => pair[1]);
    root.innerHTML = `<article class="pc-story" aria-label="Итоги года">${header}
      <div class="pc-track" aria-hidden="true">${"<i></i>".repeat(slides.length)}</div>
      <div class="pc-stack">${slides.map(([key, content]) => `<section class="pc-slide pc-${key}" aria-hidden="true">${content}</section>`).join("")}</div>
      <nav class="pc-nav" aria-label="Листать карточки">
        <button class="pc-back" type="button" aria-label="Предыдущая карточка" hidden>
          <svg viewBox="0 0 24 24"><path d="M19 12H5m7 7-7-7 7-7"/></svg>
        </button>
        <span class="pc-index" aria-live="polite" aria-atomic="true"></span>
        <button class="pc-next" type="button"><span></span>
          <svg viewBox="0 0 24 24"><path/></svg>
        </button>
        <button class="pc-share" type="button" aria-label="Поделиться итогом" title="Поделиться итогом" hidden>
          <svg viewBox="0 0 24 24"><path d="M12 14V3M7 8l5-5 5 5M5 12H4v9h16v-9h-1"/></svg>
        </button>
      </nav></article>`;
    const q = (sel) => root.querySelector(sel);
    const pages = Array.from(root.querySelectorAll(".pc-slide"));
    const track = Array.from(root.querySelectorAll(".pc-track i"));
    const back = q(".pc-back"),
      next = q(".pc-next"),
      index = q(".pc-index"),
      share = q(".pc-share");
    const last = pages.length - 1;
    let current = 0;
    function show(n) {
      if (n < 0 || n > last) return;
      current = n;
      pages.forEach((el, i) => {
        el.setAttribute("aria-hidden", String(i !== n));
        track[i].classList.toggle("past", i <= n);
      });
      index.textContent = `${n + 1} / ${pages.length}`;
      index.setAttribute(
        "aria-label",
        index.textContent + " · " + pages[n].querySelector("h2").textContent,
      );
      back.hidden = n === 0;
      if (n) tg.BackButton?.show();
      else tg.BackButton?.hide();
      share.hidden = n !== last || !tg.openTelegramLink;
      next.querySelector("span").textContent =
        n === 0 ? "Листать рекап" : n === last ? "К началу" : "Дальше";
      next
        .querySelector("path")
        .setAttribute("d", n === last ? "M3 11a9 9 0 1 1 3 8M3 4v7h7" : "M5 12h14m-7-7 7 7-7 7");
    }
    const previous = () => show(current - 1);
    back.onclick = previous;
    next.onclick = () => show((current + 1) % pages.length);
    tg.BackButton?.onClick(previous);
    share.onclick = () => {
      // Telegram opens the recipient chooser. No names, link selector or answers leave the app.
      const text = `${d.mode === "group" ? "Наш" : "Мой"} год в PoopCheck · ${d.year}\n${d.total} ${marks(d.total)} 💩\nПримерно ${mass(d.estimate.grams)} ${d.estimate.animal} и ${number(d.estimate.water)} л воды.`;
      tg.openTelegramLink(
        "https://t.me/share/url?url=https%3A%2F%2Ft.me%2Fpoopcheck_bot&text=" + encodeURIComponent(text),
      );
    };
    document.addEventListener("keydown", (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.repeat) return;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        previous();
      }
      if (e.key === "ArrowRight") {
        e.preventDefault();
        show(current + 1);
      }
    });
    const surface = q(".pc-stack");
    let drag;
    surface.addEventListener("pointerdown", (e) => {
      if (!e.isPrimary || e.button !== 0) return;
      drag = [e.clientX, e.clientY];
      surface.setPointerCapture?.(e.pointerId);
    });
    surface.addEventListener("pointercancel", () => {
      drag = null;
    });
    surface.addEventListener("pointerup", (e) => {
      if (!drag || !e.isPrimary) return;
      const x = e.clientX - drag[0],
        y = e.clientY - drag[1];
      drag = null;
      if (Math.abs(x) > 42 && Math.abs(x) > 1.65 * Math.abs(y)) show(current + (x < 0 ? 1 : -1));
    });
    show(0);
  }

  function message(text, retry) {
    root.innerHTML = `<div class="pc-status">${logo}<p role="status"></p></div>`;
    root.querySelector("p").textContent = text;
    if (retry) {
      const nav = document.createElement("div");
      nav.className = "pc-nav";
      const button = document.createElement("button");
      button.className = "pc-next";
      button.textContent = "Попробовать снова";
      button.onclick = load;
      nav.append(button);
      root.querySelector(".pc-status").append(nav);
    }
  }
  async function load() {
    message("Собираем итоги года…");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const d = await window.PoopLive.recap(controller.signal);
      if (!Number.isInteger(d?.total) || !Number.isInteger(d.year)) throw new Error();
      showRecap(d);
    } catch (error) {
      if (error.status === 403)
        message(
          "Проверь участие в чате и открой рекап через /stats. Итоги доступны с 30 декабря по 3 января.",
        );
      else if (error.status === 409) message(error.message);
      else if (error.status === 401) message("Открой рекап заново из Telegram.");
      else message("Не удалось загрузить рекап.", true);
    } finally {
      clearTimeout(timer);
    }
  }
  load();
})();
