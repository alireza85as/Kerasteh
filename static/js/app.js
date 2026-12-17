/* کراسته — shared helpers (vanilla JS, no dependencies) */
(function () {
  "use strict";

  var FA_TO_EN = {
    "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
    "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
  };

  function toEnDigits(value) {
    return String(value == null ? "" : value).replace(/[۰-۹٠-٩]/g, function (ch) {
      return FA_TO_EN[ch];
    });
  }

  function faDigits(value) {
    return String(value == null ? "" : value).replace(/\d/g, function (d) {
      return "۰۱۲۳۴۵۶۷۸۹"[+d];
    });
  }

  function formatToman(value) {
    var grouped = String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return faDigits(grouped).replace(/,/g, "٬");
  }

  function initEntryForm() {
    var form = document.querySelector("[data-entry-form]");
    if (!form) return;

    var kindRadios = form.querySelectorAll("[data-kind-radio]");
    var repairOnlyFields = form.querySelectorAll("[data-repair-only]");
    var amountInput = form.querySelector("#id_amount");
    var amountPreview = form.querySelector("[data-amount-preview]");
    var dateInput = form.querySelector("#id_date_jalali");

    function syncKind() {
      var selected = form.querySelector("[data-kind-radio]:checked");
      var isParts = selected && selected.value === "supplies";
      repairOnlyFields.forEach(function (element) {
        element.hidden = !!isParts;
      });
    }

    kindRadios.forEach(function (radio) {
      radio.addEventListener("change", syncKind);
    });
    syncKind();

    if (amountInput && amountPreview) {
      var updatePreview = function () {
        var digits = toEnDigits(amountInput.value).replace(/[^0-9]/g, "");
        if (!digits) {
          amountPreview.hidden = true;
          amountPreview.textContent = "";
          return;
        }
        amountPreview.textContent = formatToman(digits) + " تومان";
        amountPreview.hidden = false;
      };
      amountInput.addEventListener("input", updatePreview);
      updatePreview();
    }

    form.querySelectorAll("[data-date-quick]").forEach(function (button) {
      button.addEventListener("click", function () {
        if (dateInput) dateInput.value = button.getAttribute("data-date-quick") || "";
      });
    });
  }

  function initPhoneExport() {
    var modal = document.querySelector("[data-export-modal]");
    if (!modal) return;

    var form = modal.querySelector("form");
    var previewUrl = modal.getAttribute("data-preview-url") || "";
    var countEl = modal.querySelector("[data-export-count]");
    var namesRow = form.querySelector("[data-export-names-row]");
    var namesInput = namesRow ? namesRow.querySelector("input") : null;
    var timer = null;
    var requestSeq = 0;
    var SCOPE_LABELS = { month: "ماه جاری", all: "همه زمان‌ها" };

    function scopeLabel() {
      var selected = form.querySelector("input[name='scope']:checked");
      return (selected && SCOPE_LABELS[selected.value]) || "";
    }

    function syncNamesOption() {
      if (!namesRow || !namesInput) return;
      var selected = form.querySelector("input[name='format']:checked");
      var supportsNames =
        !!selected && selected.getAttribute("data-supports-names") === "true";
      namesInput.disabled = !supportsNames;
      namesRow.classList.toggle("check-row--disabled", !supportsNames);
    }

    function refreshCount() {
      if (!previewUrl || !countEl) return;
      var seq = ++requestSeq;
      var params = new URLSearchParams(new FormData(form)).toString();
      countEl.textContent = "در حال شمارش…";
      countEl.hidden = false;
      fetch(previewUrl + "?" + params, { headers: { "Accept": "application/json" } })
        .then(function (response) {
          return response.ok ? response.json() : null;
        })
        .then(function (data) {
          if (seq !== requestSeq) return;
          if (!data || data.count == null) {
            countEl.hidden = true;
            return;
          }
          countEl.textContent =
            faDigits(data.count) + " شماره برای دانلود — " + scopeLabel();
          countEl.hidden = false;
        })
        .catch(function () {
          if (seq !== requestSeq) return;
          countEl.hidden = true;
        });
    }

    function queueRefresh() {
      if (timer) clearTimeout(timer);
      timer = setTimeout(refreshCount, 200);
    }

    document.querySelectorAll("[data-export-open]").forEach(function (button) {
      button.addEventListener("click", function () {
        if (typeof modal.showModal === "function") {
          modal.showModal();
          syncNamesOption();
          refreshCount();
        } else {
          window.location.href = form.action + "?" + new URLSearchParams(new FormData(form));
        }
      });
    });

    modal.querySelectorAll("[data-export-close]").forEach(function (button) {
      button.addEventListener("click", function () {
        modal.close();
      });
    });

    modal.addEventListener("click", function (event) {
      if (event.target === modal) modal.close();
    });

    form.addEventListener("change", function () {
      syncNamesOption();
      queueRefresh();
    });
    form.addEventListener("submit", function () {
      modal.close();
    });
  }

  function init() {
    initEntryForm();
    initPhoneExport();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  window.Kerasteh = { toEnDigits: toEnDigits, faDigits: faDigits, formatToman: formatToman };
})();
