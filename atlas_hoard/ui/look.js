"use strict";
// What the views share: words in two languages, dates and small pieces of the page.
(function (root) {
  const english = () => /^en/i.test(document.documentElement?.lang || "");
  const say = (es, en) => english() ? en : es;
  const make = (tag, props = {}, ...children) => {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") el.className = value;
      else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
      else if (key in el && typeof value !== "string") el[key] = value;
      else el.setAttribute(key, value === true ? "" : value);
    }
    el.append(...children.flat().filter(child => child !== undefined && child !== null && child !== false));
    return el;
  };
  const extension = file => (/\.([a-z0-9]+)$/i.exec(file.relative_path || file.source_path || file.path || "")?.[1] || "").toLowerCase();
  const when = seconds => {
    const date = new Date(seconds * 1000), now = new Date(), lang = english() ? "en-GB" : "es-ES";
    const days = Math.round((new Date(now.toDateString()) - new Date(date.toDateString())) / 864e5);
    const time = date.toLocaleTimeString(lang, {hour:"2-digit", minute:"2-digit"});
    if (days === 0) return say("Hoy", "Today") + ", " + time;
    if (days === 1) return say("Ayer", "Yesterday") + ", " + time;
    return date.toLocaleDateString(lang, {day:"numeric", month:"short", ...(date.getFullYear() !== now.getFullYear() ? {year:"numeric"} : {})}).replace(".", "");
  };
  root.atlasLook = {say, make, extension, when};
})(typeof globalThis !== "undefined" ? globalThis : this);
