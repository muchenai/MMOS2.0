const exchange = document.getElementById("material-exchange");
if (exchange && window.location.hash.length > 1) {
  const token = window.location.hash.slice(1);
  const params = new URLSearchParams(window.location.search);
  params.set("token", token);
  window.location.replace(window.location.pathname + "?" + params.toString());
}

const returnButton = document.getElementById("return-to-hr");
if (returnButton) {
  returnButton.addEventListener("click", () => {
    window.location.assign(returnButton.dataset.returnUrl || "/hr/onboarding-materials");
  });
}

const materials = document.getElementById("materials");
if (materials) {
  const identity = materials.elements.identity_type;
  const previous = materials.elements.has_previous_name;
  function updateFields() {
    const foreign = Boolean(identity.value) && identity.value !== "中国大陆居民";
    for (const name of ["entered_on", "leaves_on"]) {
      const field = materials.elements[name];
      const wrapper = field.closest(".field");
      wrapper.hidden = !foreign;
      field.required = foreign;
      const mark = wrapper.querySelector(".required-mark");
      if (mark) mark.hidden = !foreign;
    }
    const oldName = materials.elements.previous_name;
    const oldWrapper = oldName.closest(".field");
    const needOldName = previous.value === "1";
    oldWrapper.hidden = !needOldName;
    oldName.required = needOldName;
    const oldMark = oldWrapper.querySelector(".required-mark");
    if (oldMark) oldMark.hidden = !needOldName;
  }
  identity.addEventListener("change", updateFields);
  previous.addEventListener("change", updateFields);
  updateFields();

  const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
  const PASTE_MIME_TO_EXT = { "image/png": ".png", "image/jpeg": ".jpg" };
  const GENERIC_PASTE_NAME = /^(?:image|blob|clipboard|screenshot|pasted[-_ ]?image)(?:\.[a-z0-9]+)?$/i;
  const isTouchOrMobile =
    (typeof window.matchMedia === "function" &&
      window.matchMedia("(hover: none) and (pointer: coarse)").matches) ||
    /android|iphone|ipad|ipod|mobile/i.test(navigator.userAgent || "");
  const shortcut = /mac/i.test(navigator.platform || navigator.userAgent || "") ? "⌘V" : "Ctrl+V";

  function pad2(value) {
    return String(value).padStart(2, "0");
  }

  function formatStamp(now) {
    return (
      now.getFullYear() +
      pad2(now.getMonth() + 1) +
      pad2(now.getDate()) +
      "-" +
      pad2(now.getHours()) +
      pad2(now.getMinutes()) +
      pad2(now.getSeconds())
    );
  }

  function formatFileSize(bytes) {
    if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + " MB";
    if (bytes >= 1024) return Math.max(1, Math.round(bytes / 1024)) + " KB";
    return bytes + " B";
  }

  function extractPasteFile(clipboardData) {
    if (!clipboardData) return null;
    const files = [];
    if (clipboardData.items) {
      for (let i = 0; i < clipboardData.items.length; i += 1) {
        const item = clipboardData.items[i];
        if (item && item.kind === "file" && typeof item.getAsFile === "function") {
          const candidate = item.getAsFile();
          if (candidate) files.push(candidate);
        }
      }
    }
    if (!files.length && clipboardData.files && clipboardData.files.length) {
      for (let i = 0; i < clipboardData.files.length; i += 1) {
        if (clipboardData.files[i]) files.push(clipboardData.files[i]);
      }
    }
    return files.find(file => (file.type || "").startsWith("image/")) || files[0] || null;
  }

  function normalizeIntakeFile(file) {
    const mime = (file.type || "").toLowerCase();
    const ext = PASTE_MIME_TO_EXT[mime];
    if (!ext) return file;
    const trimmed = (file.name || "").trim();
    if (!trimmed || GENERIC_PASTE_NAME.test(trimmed)) {
      return new File([file], "粘贴截图-" + formatStamp(new Date()) + ext, {
        type: mime,
        lastModified: file.lastModified || Date.now(),
      });
    }
    if (mime === "image/jpeg" && /\.jpeg$/i.test(trimmed)) {
      return new File([file], trimmed.replace(/\.jpeg$/i, ".jpg"), {
        type: mime,
        lastModified: file.lastModified || Date.now(),
      });
    }
    if (!/\.[a-z0-9]{1,8}$/i.test(trimmed)) {
      return new File([file], trimmed + ext, {
        type: mime,
        lastModified: file.lastModified || Date.now(),
      });
    }
    return file;
  }

  for (const fieldName of ["identity_file", "education_file", "bank_file"]) {
    const input = materials.elements[fieldName];
    if (!input || input.type !== "file") continue;
    const control = input.closest(".file-upload-control");
    if (!control) continue;
    const triggerBtn = control.querySelector("[data-file-trigger]");
    const nameDisplay = control.querySelector("[data-file-name]");
    const clearBtn = control.querySelector("[data-file-clear]");

    function syncFileDisplay() {
      const chosen = input.files?.[0];
      if (chosen) {
        if (nameDisplay) {
          nameDisplay.textContent = chosen.name + "（" + formatFileSize(chosen.size) + "）";
          nameDisplay.classList.add("has-file");
        }
        if (triggerBtn) triggerBtn.textContent = "重新选择";
        if (clearBtn) clearBtn.hidden = false;
      } else {
        if (nameDisplay) {
          nameDisplay.textContent = "未选择文件";
          nameDisplay.classList.remove("has-file");
        }
        if (triggerBtn) triggerBtn.textContent = "选择文件";
        if (clearBtn) clearBtn.hidden = true;
      }
    }

    if (triggerBtn) {
      triggerBtn.addEventListener("click", () => input.click());
    }
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        input.value = "";
        input.dispatchEvent(new Event("change", { bubbles: true }));
      });
    }
    input.addEventListener("change", syncFileDisplay);
    syncFileDisplay();
  }

  for (const fieldName of ["identity_file", "education_file"]) {
    if (isTouchOrMobile) break;
    const input = materials.elements[fieldName];
    if (!input || input.type !== "file") continue;
    const pasteZoneLabel = fieldName === "identity_file" ? "证件粘贴上传区" : "学历证明粘贴上传区";
    const box = document.createElement("div");
    box.className = "paste-upload-box";

    const zone = document.createElement("div");
    zone.className = "paste-upload-zone";
    zone.tabIndex = 0;
    zone.dataset.pasteField = fieldName;
    zone.setAttribute("aria-label", pasteZoneLabel);
    const idleText = "或点击此处按 " + shortcut + " 粘贴截图（PNG / JPG）";
    const readyText = "已就绪，请按 " + shortcut + " 粘贴截图（PNG / JPG）";
    zone.textContent = idleText;

    const status = document.createElement("p");
    status.className = "paste-upload-status";
    status.setAttribute("aria-live", "polite");
    status.hidden = true;

    const err = document.createElement("p");
    err.className = "paste-upload-error";
    err.setAttribute("role", "alert");
    err.hidden = true;

    box.append(zone, status, err);
    const anchor =
      input.closest(".file-upload-control") ||
      (input.parentElement?.tagName === "LABEL" ? input.parentElement : input);
    anchor.insertAdjacentElement("afterend", box);

    zone.addEventListener("click", () => zone.focus());
    zone.addEventListener("focus", () => {
      zone.classList.add("is-focused");
      zone.textContent = readyText;
    });
    zone.addEventListener("blur", () => {
      zone.classList.remove("is-focused");
      zone.textContent = idleText;
    });

    let lastPastedFile = null;

    input.addEventListener("change", () => {
      err.hidden = true;
      const chosen = input.files?.[0];
      if (!chosen || chosen !== lastPastedFile) {
        lastPastedFile = null;
        status.hidden = true;
        status.textContent = "";
      }
    });

    zone.addEventListener("paste", event => {
      event.preventDefault();
      event.stopPropagation();
      err.hidden = true;
      const raw = extractPasteFile(event.clipboardData);
      if (!raw) {
        err.textContent = "剪贴板中未检测到可上传的图片或文件。";
        err.hidden = false;
        return;
      }
      const normalized = normalizeIntakeFile(raw);
      const mime = (normalized.type || "").toLowerCase();
      const allowedMime = mime === "image/png" || mime === "image/jpeg" || mime === "application/pdf";
      if (!allowedMime || !/\.(pdf|png|jpe?g)$/i.test(normalized.name)) {
        err.textContent = "请上传或粘贴有效 PDF、PNG 或 JPG 文件。";
        err.hidden = false;
        return;
      }
      if (normalized.size > MAX_ATTACHMENT_BYTES) {
        err.textContent = "文件超过 10MB 大小限制。";
        err.hidden = false;
        return;
      }
      if (typeof DataTransfer !== "function") {
        err.textContent = "当前浏览器不支持直接粘贴文件，请点击上方按钮选择文件。";
        err.hidden = false;
        return;
      }
      const transfer = new DataTransfer();
      transfer.items.add(normalized);
      lastPastedFile = normalized;
      input.files = transfer.files;
      status.textContent = "已粘贴：" + normalized.name + "（" + formatFileSize(normalized.size) + "）";
      status.hidden = false;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }

  const feedback = document.getElementById("material-feedback");
  const submit = materials.querySelector("button[type=submit]");

  function showFeedback(message, fields = {}) {
    feedback.replaceChildren();
    const list = document.createElement("ul");
    for (const [name, errors] of Object.entries(fields)) {
      const labelEl = materials.elements[name]?.labels?.[0];
      const label =
        labelEl?.querySelector(".field-label-text")?.textContent?.trim() ||
        labelEl?.textContent?.replace(/^\*\s*/, "").trim();
      for (const error of errors) {
        const line = document.createElement("li");
        line.textContent = label ? label + " " + error.message : error.message;
        list.append(line);
      }
    }
    const title = document.createElement("p");
    title.textContent = message;
    feedback.append(title);
    if (list.childElementCount) feedback.append(list);
    feedback.hidden = false;
    feedback.focus();
  }

  const MAINLAND_PHONE_RE = /^1[3-9]\d{9}$/;
  const INTERNATIONAL_PHONE_RE = /^\+[1-9]\d{6,14}$/;
  const MAINLAND_ID_RE = /^[1-9]\d{5}(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{3}[\dX]$/;
  const MAINLAND_ID_WEIGHTS = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2];
  const MAINLAND_ID_CHECK_CHARS = "10X98765432";
  const NON_MAINLAND_ID_RE = /^[A-Z0-9()\-]{5,30}$/;
  const BANK_ACCOUNT_RE = /^\d{12,30}$/;

  function isValidPhone(raw) {
    const compact = String(raw || "").trim().replace(/[\s-]+/g, "");
    if (compact.startsWith("+86")) {
      return MAINLAND_PHONE_RE.test(compact.slice(3));
    }
    return MAINLAND_PHONE_RE.test(compact) || INTERNATIONAL_PHONE_RE.test(compact);
  }

  function isValidMainlandId(raw) {
    const normalized = String(raw || "").trim().replace(/\s+/g, "").toUpperCase();
    if (!MAINLAND_ID_RE.test(normalized)) return false;
    const year = Number(normalized.slice(6, 10));
    const month = Number(normalized.slice(10, 12));
    const day = Number(normalized.slice(12, 14));
    const dt = new Date(Date.UTC(year, month - 1, day));
    if (
      dt.getUTCFullYear() !== year ||
      dt.getUTCMonth() + 1 !== month ||
      dt.getUTCDate() !== day
    ) {
      return false;
    }
    let total = 0;
    for (let i = 0; i < 17; i += 1) {
      total += Number(normalized[i]) * MAINLAND_ID_WEIGHTS[i];
    }
    return normalized[17] === MAINLAND_ID_CHECK_CHARS[total % 11];
  }

  function validateClientFields() {
    const errors = {};
    const addError = (name, message) => {
      if (!errors[name]) errors[name] = [];
      errors[name].push({ message });
    };
    const phoneVal = materials.elements.phone?.value || "";
    if (!isValidPhone(phoneVal)) {
      addError("phone", "请输入有效的 11 位大陆手机号，或以 + 开头的国际号码（如 +85291234567）。");
    }
    const emergencyPhoneVal = materials.elements.emergency_phone?.value || "";
    if (!isValidPhone(emergencyPhoneVal)) {
      addError(
        "emergency_phone",
        "请输入有效的 11 位大陆手机号，或以 + 开头的国际号码（如 +85291234567）。",
      );
    }
    const idType = materials.elements.identity_type?.value || "";
    const idNumber = String(materials.elements.identity_number?.value || "")
      .trim()
      .replace(/\s+/g, "")
      .toUpperCase();
    if (idType === "中国大陆居民") {
      if (!isValidMainlandId(idNumber)) {
        addError("identity_number", "请输入有效的 18 位中国大陆居民身份证号码。");
      }
    } else if (idType) {
      if (!(NON_MAINLAND_ID_RE.test(idNumber) && /\d/.test(idNumber))) {
        addError("identity_number", "请输入 5～30 位有效证件号码（仅支持字母、数字及连字符/括号）。");
      }
    }
    if (!materials.elements.graduation?.value) {
      addError("graduation", "请选择毕业年月。");
    }
    const bankAccount = String(materials.elements.bank_account?.value || "")
      .trim()
      .replace(/\s+/g, "");
    if (!BANK_ACCOUNT_RE.test(bankAccount)) {
      addError("bank_account", "请输入 12～30 位纯数字银行卡号。");
    }
    return errors;
  }

  materials.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const clientErrors = validateClientFields();
    if (Object.keys(clientErrors).length) {
      showFeedback("请修正以下项目，其他已选文件会保留。", clientErrors);
      return;
    }
    submit.disabled = true;
    feedback.hidden = true;
    try {
      const response = await fetch(window.location.pathname, {
        method: "POST",
        body: new FormData(materials),
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      const result = await response.json();
      if (result.submitted) {
        window.location.reload();
        return;
      }
      const fieldErrors = result.fields ?? {};
      const message = Object.keys(fieldErrors).length
        ? "请修正以下项目，其他已选文件会保留。"
        : result.error || "暂时无法确认提交结果，请重试。已选文件会保留。";
      showFeedback(message, fieldErrors);
    } catch {
      showFeedback("暂时无法确认提交结果，请重试。已选文件会保留。");
    } finally {
      submit.disabled = false;
    }
  });
}
