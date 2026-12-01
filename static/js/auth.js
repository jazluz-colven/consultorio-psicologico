(function () {
  "use strict";

  // T15: one submission only. The first `submit` disables the button and marks
  // the form as busy; any later submit is discarded. The event fires after the
  // native HTML5 validation, so required fields keep working. The CSRF field is
  // sent untouched: no token is generated, stored or rewritten in the browser.
  function initAccessForm() {
    var form = document.querySelector(".access__form");
    if (!form) {
      return;
    }

    var button = form.querySelector(".access__submit");
    var submitting = false;

    form.addEventListener("submit", function (event) {
      if (submitting) {
        event.preventDefault();
        return;
      }
      submitting = true;
      event.preventDefault();
      if (button) {
        button.disabled = true;
        button.setAttribute("aria-busy", "true");
      }
      form.setAttribute("aria-busy", "true");
      form.submit();
    });
  }

  document.addEventListener("DOMContentLoaded", initAccessForm);
})();
