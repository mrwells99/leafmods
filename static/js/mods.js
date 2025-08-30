function debounce(fn, delay) {
  let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), delay); };
}

function normalizeThumbURL(u) {
  if (!u) return '/static/img/placeholder-thumb.webp';
  if (u.startsWith('http://') || u.startsWith('https://') || u.startsWith('/')) return u;
  return `/static/${u}`;
}

document.addEventListener('DOMContentLoaded', () => {
  const searchInput = document.getElementById('search-input');
  const modResults = document.getElementById('mod-results');
  const gameId = searchInput.dataset.gameId;
  const originalModsHTML = modResults.innerHTML;

  searchInput.addEventListener('input', debounce(async () => {
    const query = searchInput.value.trim().toLowerCase();

    if (!query) {
      modResults.innerHTML = originalModsHTML;
      return;
    }

    try {
      const res = await fetch(`/search-game-mods/${gameId}?q=${encodeURIComponent(query)}`);
      const contentType = res.headers.get("content-type") || "";
      if (!res.ok || !contentType.includes("application/json")) throw new Error("Unexpected response");

      const data = await res.json();

      modResults.innerHTML = '';
      data.mods.forEach(mod => {
        const desc = (mod.description || "").trim();
        const descClass = desc.length > 60 ? 'fade-out' : '';
        const thumbURL = normalizeThumbURL(mod.thumbnail_url);

        const thumbnailHTML = thumbURL
          ? `<img loading="lazy"
                  src="${thumbURL}"
                  alt="Thumbnail"
                  class="mod-thumbnail"
                  onerror="this.onerror=null;this.src='/static/img/placeholder-thumb.webp';">`
          : `<div class="mod-thumbnail mod-thumb-placeholder">No image</div>`;

        const cardHTML = `
          <a href="/mod/${mod.id}" class="mod-card">
            ${thumbnailHTML}
            <div class="mod-footer">
              <div class="mod-title">${mod.title}</div>
              <div class="mod-bottom-row">
                <div class="mod-description ${descClass}">
                  ${desc || "No description provided."}
                </div>
                <div class="download-badge inline">${mod.downloads || 0}↓</div>
              </div>
            </div>
          </a>
        `;
        modResults.insertAdjacentHTML('beforeend', cardHTML);
      });
    } catch (err) {
      console.error("Search error:", err);
    }
  }, 150));
});