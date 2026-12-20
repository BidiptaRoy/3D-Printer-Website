// Sends files chosen in an upload field (uploads/forms.py) straight to storage. For each file: ask
// this site for a presigned URL, PUT the file there, then put the returned token in the form.
(() => {
  function put(url, headers, file, onProgress) {
    // XMLHttpRequest, because fetch can't report upload progress.
    return new Promise((resolve, reject) => {
      const request = new XMLHttpRequest();
      request.open("PUT", url);
      for (const [name, value] of Object.entries(headers)) request.setRequestHeader(name, value);
      request.upload.addEventListener("progress", (event) => onProgress(event.loaded / event.total));
      request.addEventListener("load", () => {
        if (request.status < 300) resolve();
        else reject(new Error("The upload was refused. Please try again."));
      });
      request.addEventListener("error", () => {
        reject(new Error("The upload failed. Check your connection and try again."));
      });
      request.send(file);
    });
  }

  // Submit buttons wait while anything in the form is uploading.
  function setBusy(form, change) {
    if (!form) return;
    const busy = Number(form.dataset.uploading || 0) + change;
    form.dataset.uploading = busy;
    for (const button of form.querySelectorAll("[type=submit]")) button.disabled = busy > 0;
  }

  function addItem(box, text) {
    const item = document.createElement("li");
    item.dataset.uploadItem = "";
    const label = document.createElement("span");
    label.textContent = text;
    item.append(label);
    box.querySelector("[data-upload-list]").append(item);
    return item;
  }

  function fail(item, message) {
    item.dataset.failed = "";
    const note = document.createElement("span");
    note.className = "upload__error";
    note.textContent = message;
    item.append(note);
  }

  async function upload(box, file) {
    const { kind, presignUrl, maxBytes, extensions } = box.dataset;
    const form = box.closest("form");
    const item = addItem(box, file.name);
    const progress = document.createElement("progress");
    progress.max = 1;
    progress.value = 0;
    item.append(progress);

    setBusy(form, 1);
    try {
      const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
      if (!extensions.split(",").includes(extension)) throw new Error("This file type can't be used.");
      if (file.size > Number(maxBytes)) throw new Error(`This file is over ${maxBytes / 1024 / 1024} MB.`);

      const response = await fetch(presignUrl, {
        method: "POST",
        headers: { "X-CSRFToken": form.querySelector("[name=csrfmiddlewaretoken]").value },
        body: new URLSearchParams({ kind, filename: file.name, size: file.size }),
      });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(answer.error || "The upload couldn't start. Please try again.");

      await put(answer.url, answer.headers, file, (done) => { progress.value = done; });
      const token = document.createElement("input");
      token.type = "hidden";
      token.name = box.querySelector("[type=file]").name;
      token.value = answer.token;
      item.append(token);
    } catch (error) {
      fail(item, error.message);
    } finally {
      progress.remove();
      const remove = document.createElement("button");
      remove.type = "button";
      remove.dataset.uploadRemove = "";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove ${file.name}`);
      item.append(remove);
      setBusy(form, -1);
    }
  }

  document.addEventListener("change", (event) => {
    const box = event.target.closest("[data-upload]");
    if (!box || event.target.type !== "file") return;
    const maxFiles = Number(box.dataset.maxFiles);
    const files = [...event.target.files];
    event.target.value = ""; // so the same file can be chosen again
    // A new choice clears old errors, and replaces the file where only one is allowed.
    const outdated = maxFiles === 1 ? "[data-upload-item]" : "[data-upload-item][data-failed]";
    for (const item of box.querySelectorAll(outdated)) item.remove();

    const room = maxFiles - box.querySelectorAll("[data-upload-item]").length;
    for (const file of files.slice(0, room)) upload(box, file);
    if (files.length > room) fail(addItem(box, ""), `You can add ${maxFiles} at most.`);
  });

  document.addEventListener("click", (event) => {
    event.target.closest("[data-upload-remove]")?.closest("[data-upload-item]").remove();
  });
})();
