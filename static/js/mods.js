function debounce(fn, delay) {
  let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), delay); };
}

document.addEventListener('DOMContentLoaded', () => {
  const searchInput = document.getElementById('game-search-input');
  const gameModResults = document.getElementById('game-mod-results');
  const originalMods = document.getElementById('original-mods');
  const gameId = searchInput.dataset.gameId;

  searchInput.addEventListener('input', debounce(async () => {
    const query = searchInput.value.trim().toLowerCase();

    if (!query) {
      gameModResults.innerHTML = '';
      if (originalMods) originalMods.style.display = 'flex';
      return;
    }

    try {
      const res = await fetch(`/search-game-mods/${gameId}?q=${encodeURIComponent(query)}`);
      const data = await res.json();

      if (originalMods) originalMods.style.display = 'none';
      gameModResults.innerHTML = '';

      data.mods.forEach(mod => {
        const desc = (mod.description || "").trim();
        const descClass = desc.length > 60 ? 'fade-out' : '';
        const thumbURL = mod.thumbnail_url || '/static/img/placeholder-thumb.webp';

        const cardHTML = `
          <a href="/mod/${mod.id}" class="mod-card">
            <img loading="lazy" src="${thumbURL}" alt="Thumbnail" class="mod-thumbnail">
            <div class="mod-footer">
              <div class="mod-title">${mod.title}</div>
              <div class="mod-bottom-row">
                <div class="mod-description ${descClass}">${desc || "No description provided."}</div>
                <div class="download-badge inline">${mod.downloads || 0}↓</div>
              </div>
            </div>
          </a>
        `;
        gameModResults.insertAdjacentHTML('beforeend', cardHTML);
      });
    } catch (err) {
      console.error("Game mod search error:", err);
    }
  }, 150));
});