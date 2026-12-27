(() => {
  const tasks = document.querySelectorAll("[data-request]");
  const message = document.getElementById("message");
  const feedback = document.getElementById("feedback");
  const initial = feedback.textContent;
  let generation = 0;
  for (const task of tasks) {
    task.addEventListener("click", () => {
      generation++;
      for (const item of tasks) item.setAttribute("aria-pressed", String(item === task));
      message.textContent = task.dataset.request;
      feedback.textContent = initial;
      if (feedback.getBoundingClientRect().bottom > innerHeight) {
        feedback.scrollIntoView({block: "nearest"});
      }
    });
  }
  document.getElementById("copy").addEventListener("click", async () => {
    const request = ++generation;
    try {
      await navigator.clipboard.writeText(message.textContent);
      if (request === generation) feedback.textContent = "已复制，请粘贴到和助手的对话中。";
    } catch {
      if (request !== generation) return;
      message.focus();
      const selection = window.getSelection();
      selection.selectAllChildren(message);
      feedback.textContent = "请手动复制上方这句话，再粘贴到和助手的对话中。";
    }
    feedback.scrollIntoView({block: "nearest"});
  });
})();
