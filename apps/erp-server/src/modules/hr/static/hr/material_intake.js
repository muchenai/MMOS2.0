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
      field.closest(".field").hidden = !foreign;
      field.required = foreign;
    }
    const oldName = materials.elements.previous_name;
    oldName.closest(".field").hidden = previous.value !== "1";
    oldName.required = previous.value === "1";
  }
  identity.addEventListener("change", updateFields);
  previous.addEventListener("change", updateFields);
  updateFields();

  const feedback = document.getElementById("material-feedback");
  const submit = materials.querySelector("button[type=submit]");

  function showFeedback(message, fields = {}) {
    feedback.replaceChildren();
    const list = document.createElement("ul");
    for (const [name, errors] of Object.entries(fields)) {
      const label = materials.elements[name]?.labels?.[0]?.textContent?.trim();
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

  materials.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled) return;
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
