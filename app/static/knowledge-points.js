// 会话知识点：AI 分析只返回候选，用户勾选并提交后才写库。
(function () {
  const csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  const button = document.querySelector("[data-kp-suggest]");
  if (!button) return;

  const box = document.querySelector("[data-kp-suggestions]");
  const list = document.querySelector("[data-kp-suggestion-list]");
  const mode = document.querySelector("[data-kp-suggest-mode]");
  const close = document.querySelector("[data-kp-suggest-close]");

  function render(data) {
    list.textContent = "";
    const items = data.candidates || [];
    mode.textContent =
      data.mode === "llm"
        ? "模型给出的候选，勾选后会写入课程知识点并关联本会话。"
        : "离线规则给出的候选（关键词命中与标签），勾选后才会写库。";
    if (!items.length) {
      const empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "没有新的候选。可以先手动添加，或给会话打上标签。";
      list.appendChild(empty);
    }
    items.forEach(function (item) {
      const li = document.createElement("li");
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.name = "names";
      input.value = item.name;
      input.checked = true;

      const name = document.createElement("strong");
      name.textContent = item.name;

      const badge = document.createElement("span");
      badge.className = "chip";
      badge.textContent = item.knowledge_point_id ? "已有知识点" : "新建";

      const reason = document.createElement("small");
      reason.textContent = item.reason || "";

      label.append(input, name, badge, reason);
      li.appendChild(label);
      list.appendChild(li);
    });
    box.hidden = false;
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  button.addEventListener("click", async function () {
    const original = button.textContent;
    button.disabled = true;
    button.textContent = "分析中…";
    try {
      const response = await fetch(
        "/api/conversations/" + button.dataset.conversation + "/knowledge-points/suggest",
        {
          method: "POST",
          headers: { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
          body: "{}",
        }
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "分析失败");
      render(data);
    } catch (error) {
      box.hidden = false;
      list.textContent = "";
      mode.textContent = "分析失败：" + (error.message || "未知错误");
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  });

  if (close) {
    close.addEventListener("click", function () {
      box.hidden = true;
    });
  }
})();
