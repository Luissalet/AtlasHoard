// A page small enough to run the shipping scripts in Node: a tree of elements, the selectors those scripts use, and the
// elements that index.html starts with. No layout and no styles: what needs them is tested in a browser.
const fs = require('node:fs'), vm = require('node:vm');

class Element {
  constructor(tag = 'div') { this.tag = this.localName = tag; this.nodes = []; this.attributes = {}; this.dataset = {}; this.style = {setProperty(){}}; this.listeners = {}; this.parentElement = null; this.values = {}; this.value = ''; this.hidden = false; this.namespaceURI = 'svg'; }
  get children() { return this.nodes.filter(n => n instanceof Element); }
  get id() { return this.attributes.id || ''; } set id(v) { this.attributes.id = v; }
  get className() { return this.attributes.class || ''; } set className(v) { this.attributes.class = v; }
  get textContent() { return this.nodes.map(n => n instanceof Element ? n.textContent : n).join(''); }
  set textContent(v) { this.replaceChildren(...(v === '' || v == null ? [] : [String(v)])); }
  get isConnected() { return this.tag === 'body' || Boolean(this.parentElement?.isConnected); }
  get nextElementSibling() { const all = this.parentElement?.children || []; return all[all.indexOf(this) + 1] || null; }
  get previousElementSibling() { const all = this.parentElement?.children || []; return all[all.indexOf(this) - 1] || null; }
  adopt(items) { for (const n of items) if (n instanceof Element) { n.remove(); n.parentElement = this; } return items; }
  append(...v) { this.nodes.push(...this.adopt(v)); }
  prepend(...v) { this.nodes.unshift(...this.adopt(v)); }
  replaceChildren(...v) { for (const n of this.children) n.parentElement = null; this.nodes = []; this.append(...v); }
  after(...v) { const p = this.parentElement; if (p) { p.adopt(v); p.nodes.splice(p.nodes.indexOf(this) + 1, 0, ...v); } }
  replaceWith(...v) { this.after(...v); this.remove(); }
  remove() { const p = this.parentElement; if (p) p.nodes.splice(p.nodes.indexOf(this), 1); this.parentElement = null; }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k.startsWith('data-')) this.dataset[k.slice(5).replace(/-(.)/g, (_, c) => c.toUpperCase())] = String(v); }
  getAttribute(k) { return this.attributes[k] ?? null; }
  removeAttribute(k) { delete this.attributes[k]; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  fire(type) { return this.listeners[type]?.({preventDefault(){}, target:this, currentTarget:this}); }
  contains(other) { return this === other || this.children.some(c => c.contains(other)); }
  closest(selector) { for (let e = this; e; e = e.parentElement) if (matches(e, selector)) return e; return null; }
  get all() { return this.children.flatMap(c => [c, ...c.all]); }
  querySelectorAll(selector) { return this.all.filter(e => selector.split(',').some(one => fits(e, one.trim(), this))); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  focus() {} scrollIntoView() {} setSelectionRange() {} click() { return this.fire('click'); }
}
function matches(el, compound) {
  const parts = compound.match(/[#.]?[\w-]+|\[[^\]]+\]/g) || [];
  return parts.every(p => p[0] === '#' ? el.id === p.slice(1) : p[0] === '.' ? el.className.split(' ').includes(p.slice(1)) :
    p[0] === '[' ? (([name, value]) => value === undefined ? name in el.attributes || (name === 'open' && el.open) : String(el.attributes[name] ?? el[name]) === value.replace(/^["']|["']$/g, ''))(p.slice(1, -1).split('=')) : el.tag === p);
}
function fits(el, selector) {
  const steps = selector.replace(/\s*>\s*/g, ' ').split(/\s+/);
  if (!matches(el, steps.pop())) return false;
  for (let up = el.parentElement; steps.length && up; up = up.parentElement) if (matches(up, steps.at(-1))) steps.pop();
  return !steps.length;
}
/** `{document, q}`: the elements index.html gives an id, in one body. */
function page(root = 'atlas_hoard/ui') {
  const body = new Element('body'), head = new Element('head');
  for (const [, tag, id] of fs.readFileSync(root + '/index.html', 'utf8').matchAll(/<(\w+)[^>]*?\sid="([\w-]+)"/g)) { const e = new Element(tag); e.id = id; body.append(e); }
  const document = {body, head, querySelector: s => s.startsWith('script[') ? head.querySelector('script') : body.querySelector(s), querySelectorAll: s => body.querySelectorAll(s), getElementById: id => body.querySelector('#' + id),
    createElement: t => new Element(t), createElementNS: (_, t) => new Element(t), createDocumentFragment: () => new Element('fragment'), addEventListener() {}};
  return {document, q: s => document.querySelector(s)};
}
/** Run the scripts of the page, in the order the page loads them, in a context with `globals`. */
function boot(globals, root = 'atlas_hoard/ui') {
  const made = page(root), context = vm.createContext({URLSearchParams, addEventListener() {}, setTimeout, clearTimeout, ...globals, document: made.document});
  const names = [...fs.readFileSync(root + '/index.html', 'utf8').matchAll(/src="\/([\w-]+\.js)" defer/g)].map(m => m[1]);
  for (const name of names) if (name !== 'derived-results.js' || globals.window) vm.runInContext(fs.readFileSync(`${root}/${name}`, 'utf8'), context);
  return {...made, context};
}
module.exports = {Element, page, boot};
