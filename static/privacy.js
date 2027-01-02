// The facts that depend on how this server was set up
import { textServices } from "./services.js";

const health = await fetch("/api/health").then((r) => r.json()).catch(() => ({}));
const { keepDays, contact, live } = health;
const companies = textServices(health);
if (companies.length) document.getElementById("text-to").textContent = companies.join("، أو ");
if (keepDays) document.getElementById("keep").textContent = `المكالمات وسجلاتها تنحذف تلقائيًا بعد ${keepDays} أيام.`;
if (contact) {
  const link = Object.assign(document.createElement("a"), { href: `mailto:${contact}`, textContent: contact });
  document.getElementById("contact").replaceChildren("تبي نحذف مكالماتك أو عندك سؤال؟ راسلنا على ", link);
}
if (live) {
  document.getElementById("live-voice").hidden = false;
  document.getElementById("cascade-voice").hidden = true;
}
