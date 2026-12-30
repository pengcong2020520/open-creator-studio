(() => {
  const message = document.getElementById("message");
  const feedback = document.getElementById("feedback");
  document.getElementById("copy").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(message.textContent);
      feedback.textContent = "已复制，请粘贴到和助手的对话中。";
    } catch {
      message.focus();
      const selection = window.getSelection();
      selection.selectAllChildren(message);
      feedback.textContent = "请手动复制上方这句话，再粘贴到和助手的对话中。";
    }
    feedback.scrollIntoView({block: "nearest"});
  });
})();
