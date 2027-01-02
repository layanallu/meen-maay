// App artwork on a 60 by 60 tile: one bold shape, glass layers, a soft gradient behind.
// The ic-* gradients live in index.html.

const tint = (from, to) => `radial-gradient(120% 120% at 25% 0%, ${from}, ${to})`;

const ART = {
  mail: [
    tint("#ffb3d0", "#ff5c9a"),
    '<rect x="17" y="11" width="26" height="24" rx="5" fill="url(#ic-glass)" stroke="#fff" stroke-opacity=".6" stroke-width=".7"/><path d="M11 27.5q0-3 2.8-1.8L30 35l16.2-9.3Q49 24.5 49 27.5V41a7 7 0 0 1-7 7H18a7 7 0 0 1-7-7z" fill="url(#ic-w)"/><path d="m13.5 45.5 11-10M46.5 45.5l-11-10" stroke="#e58bb0" stroke-width="1.5" stroke-linecap="round"/>',
  ],
  photos: [
    tint("#ffc9ea", "#c77dff"),
    '<rect x="20" y="12" width="28" height="28" rx="8" fill="url(#ic-glass)" stroke="#fff" stroke-opacity=".6" stroke-width=".7"/><rect x="12" y="20" width="28" height="28" rx="8" fill="url(#ic-w)"/><path d="m16 42 6.5-8.5 5 5.5 3-3.5 5.5 6.5z" fill="#b450d6" stroke="#b450d6" stroke-width="2" stroke-linejoin="round"/><circle cx="31.5" cy="28.5" r="3" fill="#ff8fc0"/>',
  ],
  note: [
    tint("#ffe79a", "#ffb340"),
    '<rect x="19" y="10" width="30" height="36" rx="6" transform="rotate(7 34 28)" fill="url(#ic-glass)" stroke="#fff" stroke-opacity=".6" stroke-width=".7"/><rect x="12" y="13" width="31" height="36" rx="6" fill="url(#ic-w)"/><path d="M19 23h17M19 31h17M19 39h7" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke="#c9b48a" stroke-width="3"/><path d="M31 36v6.5" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke="#ef6a1f" stroke-width="3"/>',
  ],
  calc: [
    tint("#9aa6c8", "#4d5880"),
    '<rect x="11" y="11" width="17.5" height="17.5" rx="6" fill="url(#ic-glass)" stroke="#fff" stroke-opacity=".6" stroke-width=".7"/><rect x="31.5" y="11" width="17.5" height="17.5" rx="6" fill="url(#ic-glass)" stroke="#fff" stroke-opacity=".6" stroke-width=".7"/><rect x="11" y="31.5" width="17.5" height="17.5" rx="6" fill="url(#ic-glass)" stroke="#fff" stroke-opacity=".6" stroke-width=".7"/><rect x="31.5" y="31.5" width="17.5" height="17.5" rx="6" fill="url(#ic-warm)"/><path d="M19.75 16v7.5M16 19.75h7.5M36.5 19.75h7.5M17 37.5l5.5 5.5M22.5 37.5 17 43M36.5 38h7.5M36.5 42.5h7.5" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke="#fff" stroke-width="2.6"/>',
  ],
  phone: [
    tint("#a5fff0", "#22bfc4"),
    '<path transform="translate(9.5 9.5) scale(1.72)" fill="url(#ic-w)" d="M6.6 10.8c1.4 2.8 3.8 5.1 6.6 6.6l2.2-2.2c.3-.3.7-.4 1-.2 1.1.4 2.3.6 3.6.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1C10.6 21 3 13.4 3 4c0-.6.4-1 1-1h3.5c.6 0 1 .4 1 1 0 1.2.2 2.4.6 3.6.1.3 0 .7-.2 1z"/>',
  ],
  files: [
    tint("#d9c8ff", "#8c62f0"),
    '<rect x="17" y="12" width="26" height="26" rx="6" fill="url(#ic-glass)" stroke="#fff" stroke-opacity=".6" stroke-width=".7"/><path d="M12 29a5 5 0 0 1 5-5h26a5 5 0 0 1 5 5v11a8 8 0 0 1-8 8H20a8 8 0 0 1-8-8z" fill="url(#ic-w)"/><path d="M25 34h10" stroke="#7a55e6" stroke-width="3.8" stroke-linecap="round"/>',
  ],
  gym: [
    tint("#ff8d7a", "#a81e3a"),
    '<path d="M14 30h32" stroke="#fff" stroke-opacity=".5" stroke-width="5" stroke-linecap="round"/><path d="M20 20v20M40 20v20" stroke="#fff" stroke-width="7" stroke-linecap="round"/>',
  ],
};

// Small, high-contrast system symbols stay legible on notification badges.
Object.assign(ART, {
  air: [
    "#353848",
    '<path fill="white" d="M27 12Q30 3 33 12V24L51 35V40L33 34V44L39 49V52L30 50L21 52V49L27 44V34L9 40V35L27 24Z"/>',
  ],
  phone: [tint("#73f783", "#0abe49"), ART.phone[1]],
  mail: [
    tint("#59caff", "#1461ed"),
    '<rect x="8" y="15" width="44" height="31" rx="5" fill="white"/><path d="M8 16L27 31Q30 33 33 31L52 16" fill="none" stroke="#328cf4" stroke-width="2.2"/>',
  ],
  note: ["#fff", '<path fill="#ffca33" d="M0 0H60V18H0Z"/><path stroke="#b3b3b9" d="M0 28H60M0 38H60M0 48H60"/>'],

  photos: [
    "#fff",
    ["#ffb509", "#ff742a", "#ef2766", "#a640b4", "#3957d7", "#13abe4", "#51c35c", "#c1d432"]
      .map(
        (c, i) =>
          `<rect x="23" y="4" width="14" height="25" rx="7" transform="rotate(${45 * i} 30 30)" fill="${c}" fill-opacity=".82"/>`,
      )
      .join(""),
  ],
  files: [
    tint("#fff", "#e6e9ef"),
    '<path fill="#1386dd" d="M7 18Q7 14 11 14H24L29 19H49Q53 19 53 23V42Q53 46 49 46H11Q7 46 7 42Z"/><rect x="7" y="22" width="46" height="25" rx="4" fill="#55b9ff"/>',
  ],
});
const line = (d, stroke = "#fff", w = 4) =>
  `<path d="${d}" stroke="${stroke}" stroke-width="${w}" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`;
const disc = (x, y, r, c = "white") => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}"/>`;
const path = (d, c = "#fff") => `<path d="${d}" fill="${c}"/>`;
const type = (str, y, size, c) =>
  `<text x="30" y="${y}" font-family="Plex,Arial" font-size="${size}" font-weight="700" fill="${c}" text-anchor="middle">${str}</text>`;
function clockFace() {
  const d = new Date(),
    minute = d.getMinutes(),
    hour = (d.getHours() % 12) + minute / 60;
  const hand = (a, len, w, c) => `<g transform="rotate(${a} 30 30)">${line("M30 32V" + (30 - len), c, w)}</g>`;
  return [
    "#08090c",
    disc(30, 30, 26) +
      Array.from(
        { length: 12 },
        (_, i) => `<g transform="rotate(${i * 30} 30 30)">${line("M30 6V9", "#333", 1.5)}</g>`,
      ).join("") +
      hand(hour * 30, 12, 3.7, "black") +
      hand(minute * 6, 19, 2.6, "black") +
      hand(d.getSeconds() * 6, 22, 1.2, "#ff7900") +
      disc(30, 30, 2.5, "#ff7900"),
  ];
}
function calendarPage() {
  const now = new Date();
  return [
    "#fff",
    type(now.toLocaleDateString("ar", { weekday: "long" }), 16, 11, "#e8313e") +
      type(now.getDate(), 49, 35, "#111"),
  ];
}
Object.assign(ART, {
  bank: [
    tint("#075870", "#002139"),
    path("M10 42V25L30 9L50 25V42L30 26Z", "#75ecd7") + path("M18 46L30 36L42 46Z"),
  ],
  msg: [tint("#8af867", "#0abd4a"), path("M30 11C2 11 1 38 16 44L12 51L24 47C59 52 64 11 30 11Z")],
  chat: [
    tint("#50e781", "#008753"),
    path("M30 8A21 21 0 1 1 19 47L8 51L11 39A21 21 0 0 1 30 8") +
      path(
        "M19 18Q22 16 24 19L27 25L24 28Q27 34 33 36L36 33L42 36Q45 39 40 42Q30 45 20 31Q15 23 19 18",
        "#00936f",
      ) +
      line("M36 17V26M32 22L36 26L40 22", "#00936f", 2.4),
  ],
  brief: [tint("#299ce2", "#0056a1"), type("out", 39, 25, "white") + line("M33 11H46V23M46 11L36 21", "white", 3)],
  food: [
    "#ffc321",
    path("M10 29H50Q49 46 30 46Q11 46 10 29", "#281700") +
      line("M20 22Q15 17 22 12M31 22Q26 17 33 12M42 22Q37 17 44 12", "#281700", 3.5) +
      line("M23 34Q30 41 37 34", "#ffcd21", 2.6),
  ],
  map: [
    "#f2e3bd",
    path("M0 0H30L14 60H0Z", "#79d58e") +
      path("M60 10L28 60H60Z", "#70bcff") +
      line("M-4 9L62 49M36 -4L16 65", "#fff", 8) +
      line("M-3 53L25 39L32 16", "#186aff", 5) +
      disc(32, 16, 9) +
      disc(32, 16, 6, "#f34342"),
  ],
});

// Device marks share the same 60-unit canvas at every size.
const spokes = (n, shape) =>
  Array.from({ length: n }, (_, i) => `<g transform="rotate(${(i * 360) / n} 30 30)">${shape}</g>`).join("");
Object.assign(ART, {
  gear: [
    tint("#e4e7ee", "#676f80"),
    disc(30, 30, 26, "#57616d") +
      disc(30, 30, 24, "#18202c") +
      spokes(36, line("M30 7V12", "#bfc6cf", 1.45)) +
      disc(30, 30, 18, "#c6cbd0") +
      disc(30, 30, 16, "#303949") +
      spokes(8, path("M27 14L28 26H32L33 14Z", "#aeb5c2")) +
      disc(30, 30, 10, "#7b8591") +
      disc(30, 30, 8, "#dddfe3") +
      disc(30, 30, 5, "#293341"),
  ],
  signal: [
    tint("#ad60ff", "#4312ac"),
    line("M9 34Q14 51 23 31L29 18Q33 9 38 17", "#71ffe2", 7) +
      line("M22 42Q27 51 34 34L40 22Q47 9 51 26", "white", 7) +
      disc(45, 40, 4, "#f2c3ff"),
  ],
  bag: [
    tint("#ff9973", "#de1755"),
    line("M21 25V19A9 9 0 0 1 39 19V25", "#fff3c1", 4) +
      path("M12 20H48L51 43Q51 50 43 50H17Q9 50 9 43Z", "#fff8f1") +
      path(
        "M18 33Q18 25 24 27Q30 28 30 35Q31 26 38 27Q46 28 41 34Q37 38 30 36Q32 41 37 44L31 43L30 38L27 44L22 43L28 36Q19 38 18 33",
        "#ef3b65",
      ) +
      disc(30, 35, 2.5, "#ffc541"),
  ],
  tag: [
    tint("#118160", "#023f36"),
    path("M11 25H49V45Q49 50 44 50H16Q11 50 11 45Z", "#fff5d6") +
      path("M18 35H28V50H18ZM32 35H43V43H32Z", "#056049") +
      [0, 1, 2, 3, 4]
        .map((i) =>
          path(
            `M${11 + i * 7.6} 12H${18.6 + i * 7.6}L${16.8 + i * 8.8} 25a4.4 4.4 0 0 1-8.8 0Z`,
            i % 2 ? "#fff0cb" : "#c1f66c",
          ),
        )
        .join(""),
  ],
  home: [
    tint("#ffc488", "#cf5a39"),
    disc(41, 17, 7, "#ffdf76") +
      path("M8 31L26 13L43 30V50H8Z", "#fffaee") +
      path("M34 36L43 27L52 36V50H34Z", "#943829") +
      path("M18 50V37A7 7 0 0 1 32 37V50Z", "#ce6743") +
      path("M40 38H46V44H40Z", "#ffedbc"),
  ],
  agents: [
    tint("#263558", "#060b22"),
    spokes(3, line("M30 10C53 10 55 37 34 43", "#60d2ff", 3.4) + disc(30, 10, 5, "#95fdff")) +
      disc(30, 30, 10, "#6755db") +
      path("M30 20Q31 29 39 30Q31 31 30 40Q29 31 21 30Q29 29 30 20", "#fff"),
  ],
  tips: [
    tint("#ffe98a", "#f4a300"),
    path("M30 9a15 15 0 0 0-9 27c2 1.600 3 3.200 3 5h12c0-1.800 1-3.400 3-5a15 15 0 0 0-9-27Z", "#fffdf2") +
      line("M25 27L30 31L35 27M30 31V40", "#f0a000", 2.6) +
      path("M24.500 43.500H35.500V46H24.500ZM26 48H34Q33 51.500 30 51.500Q27 51.500 26 48Z", "#7a4a00"),
  ],
  tokens: [
    tint("#5434ac", "#160f30"),
    path("M9 21L30 9L51 21V42L30 53L9 42Z", "#ab8cff") +
      path("M9 21L30 33L51 21L30 9Z", "#ede6ff") +
      path("M30 33L51 21V42L30 53Z", "#7553d7") +
      line("M9 31L30 43L51 31", "#241945", 3) +
      path("M30 14L42 21L30 28L18 21Z", "#8b61ed"),
  ],
});

export function artwork(name) {
  if (name === "clock") return clockFace();
  if (name === "calendar") return calendarPage();
  return ART[name];
}
