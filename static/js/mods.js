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