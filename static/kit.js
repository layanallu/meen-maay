// Small building blocks shared by the phone apps.
import { artwork } from "./icons.js";

export const $ = (id) => document.getElementById(id);

export function el(tag, className = "", ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

export function button(className, onClick, ...children) {
  const node = el("button", className, ...children);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

export function icon(name) {
  const box = el("span", "app-icon");
  const art = artwork(name);
  if (art) {
    box.classList.add("art");
    box.style.background = art[0];
    box.innerHTML = `<svg viewBox="0 0 60 60" aria-hidden="true">${art[1]}</svg>`;
    return box;
  }
  box.innerHTML = "<svg><use></use></svg>";
  box.querySelector("use").setAttribute("href", `#i-${name}`);
  return box;
}

export const initial = (name) => name.replace(/^ال/, "")[0];

// --- Size of the phone ---
// A real phone shows the app on its whole screen. On a computer the drawn phone keeps the proportions of a
// real one, and gets smaller as a whole in a short window instead of being pressed into a square.
const FRAME = 28;
let scale = 1;

export function fitPhone() {
  const phone = document.getElementById("phone");
  const drawn = matchMedia("(min-width: 760px)").matches;
  const room = window.innerHeight - 8;
  const height = Math.max(780, Math.min(852, room - FRAME));
  scale = drawn ? Math.min(1, room / (height + FRAME)) : 1;
  phone.style.zoom = scale === 1 ? "" : scale;
  phone.style.height = drawn ? `${height}px` : "";
  phone.style.width = drawn ? `${Math.round(375 + (height - 780) / 4)}px` : "";
}

// Where a finger is, in the phone's own pixels, so what is dragged stays under it at any size.
export const px = (event) => event.clientX / scale;
export const py = (event) => event.clientY / scale;
export const inPhone = (length) => length / scale;
