// The facts that depend on how this server was set up
const { keepDays, contact } = await fetch("/api/health").then((r) => r.json()).catch(() => ({}));
if (keepDays) document.getElementById("keep").textContent = `المكالمات وسجلاتها تنحذف تلقائيًا بعد ${keepDays} أيام.`;
if (contact) {
  const link = Object.assign(document.createElement("a"), { href: `mailto:${contact}`, textContent: contact });
  document.getElementById("contact").replaceChildren("تبي نحذف مكالماتك أو عندك سؤال؟ راسلنا على ", link);
}
