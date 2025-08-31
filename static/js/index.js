function slugifyHyphen(name) {
  try {
    name = name.normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
  } catch (e) {}
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .replace(/-+/g, '-');
}

function normalizeThumbURL(u) {
  if (!u) return null;
  return u;
}

function debounce(fn, delay) {
  let t; 
  return (...args) => { 
    clearTimeout(t); 
    t = setTimeout(() => fn(...args), delay); 
  };
}