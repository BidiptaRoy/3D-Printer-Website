// Reloads the order page when its photo-to-model task moves on. Asking is also what lets the server
// check the task. Only on the page while a task is running (templates/figurines/status.html).
(() => {
  const box = document.querySelector("[data-poll-url]");
  if (!box) return;
  setInterval(async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(box.dataset.pollUrl);
      if (!response.ok) return;
      const { status, ai_status: aiStatus } = await response.json();
      if (`${status}/${aiStatus}` !== box.dataset.pollStatus) location.reload();
    } catch {
      // Offline for a moment: try again next time.
    }
  }, 10000);
})();
