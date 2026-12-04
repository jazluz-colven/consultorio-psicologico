(function () {
  "use strict";

  // RF-7/CL-2: one submission only (HU-006 pattern). Each admin form binds its
  // own flag; the first submit disables the button and marks the form as busy,
  // and any later submit is discarded. The `submit` event only fires once the
  // HTML5 validation has passed, so native validation stays intact.
  //
  // Spec 020 RF-13: the CSRF token is a hidden form field rendered by the
  // server; this script never generates, reads or stores it (no client-side
  // storage). The form keeps its native POST submission so the server-side
  // guard can render its contractual 401/403 responses (with their
  // no-store/no-referrer headers) instead of a client-side JavaScript flow.
  function initAdminForms() {
    var forms = document.querySelectorAll(".admin__form");
    if (!forms.length) {
      return;
    }

    Array.prototype.forEach.call(forms, function (form) {
      var button = form.querySelector(".admin__submit");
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
    });
  }

  document.addEventListener("DOMContentLoaded", initAdminForms);
})();
