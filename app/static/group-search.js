// 群组邀请：输入时搜索可加入的账号，填充 datalist。
(function () {
  const input = document.querySelector("[data-account-search]");
  if (!input) return;
  const list = document.getElementById("account-options");
  if (!list) return;

  let timer = null;

  async function search(query) {
    try {
      const url =
        "/api/groups/search?group_id=" +
        encodeURIComponent(input.dataset.group) +
        "&q=" +
        encodeURIComponent(query);
      const response = await fetch(url, { headers: { Accept: "application/json" } });
      if (!response.ok) return;
      const data = await response.json();
      list.textContent = "";
      (data.items || []).forEach(function (item) {
        const option = document.createElement("option");
        option.value = item.username;
        option.label = item.display_name;
        list.appendChild(option);
      });
    } catch (error) {
      // 搜索失败时保留手动输入用户名
    }
  }

  input.addEventListener("input", function () {
    clearTimeout(timer);
    const query = input.value.trim();
    if (!query) {
      list.textContent = "";
      return;
    }
    timer = setTimeout(function () {
      search(query);
    }, 250);
  });
})();
