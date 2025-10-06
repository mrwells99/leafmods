function guardForm(formId, buttonId) {
  const form = document.getElementById(formId);
  const btn = document.getElementById(buttonId);
  if (!form) return;
  let submitting = false;
  form.addEventListener('submit', function (e) {
    if (submitting) { e.preventDefault(); return; }
    const tokenField = form.querySelector('textarea[name="g-recaptcha-response"], input[name="g-recaptcha-response"]');
    if (!tokenField || !tokenField.value) {
      e.preventDefault();
      try { grecaptcha.reset(); } catch (_) {}
      alert("Please complete the CAPTCHA before submitting.");
      return;
    }
    submitting = true;
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy','true'); }
  });
}

document.addEventListener('DOMContentLoaded', function () {
  guardForm('login-form', 'login-btn');
  guardForm('register-form', 'register-btn');
  // Remove the template syntax line that was causing issues
});
/*
const modsBookmarkButton = document.querySelector('.mods-bookmark-button')
const bookmarkPic = document.querySelector('.mods-bookmark-button>img')
const isBookmarked = {{ 'true' if game_bookmarked else 'false' }};

function bookmarkButton() {
  modsBookmarkButton.addEventListener('click', () => {
    if (!isBookmarked) {
      modsBookmarkButton.disabled = true
      modsBookmarkButton.classList.remove('mods-bookmark-button-unpress')
      modsBookmarkButton.classList.add('mods-bookmark-button-press')
      bookmarkPic.src = '/static/img/bookmark-leafmods.jpg'
      setTimeout(() => {
        modsBookmarkButton.disabled = false
      },400)
    } else {
        modsBookmarkButton.disabled = true
        modsBookmarkButton.classList.remove('mods-bookmark-button-press')
        modsBookmarkButton.classList.add('mods-bookmark-button-unpress')
        bookmarkPic.src = '/static/img/bookmark-outline-leafmods.jpeg'
        setTimeout(() => {
          modsBookmarkButton.disabled = false
        },400)
    }
      
  })
}
bookmarkButton()
*/