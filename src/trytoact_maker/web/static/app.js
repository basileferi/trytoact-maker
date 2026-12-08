"use strict";

const $ = (id) => document.getElementById(id);
const form = $("job-form");
const submit = $("submit");
const formError = $("form-error");
let maxUploadBytes = 0;

function showError(message) {
  formError.textContent = message;
  formError.hidden = false;
}

function setBusy(busy) {
  submit.disabled = busy;
  for (const el of form.elements) el.disabled = busy;
}

function showProgress(value, text) {
  $("progress-block").hidden = false;
  $("progress").value = value;
  $("progress-text").textContent = text;
}

async function api(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  if (response.status === 401) {
    window.location.replace("/login");
    throw new Error("Session expirée.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "Erreur du serveur.");
  return data;
}

async function init() {
  const me = await api("/api/me");
  maxUploadBytes = me.maxUploadMb * 1024 * 1024;
  $("whoami").textContent = me.username;
  $("url-block").hidden = !me.allowYoutube;
  $("limits").textContent =
    `Vidéo de ${me.maxDurationMin} min maximum, ${me.maxUploadMb} Mo maximum. ` +
    "Compte environ une minute de calcul par minute de vidéo.";
}

$("logout").addEventListener("click", async () => {
  await fetch("/api/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
  window.location.replace("/login");
});

function upload(body) {
  // XMLHttpRequest pour afficher la progression de l'envoi.
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/jobs");
    xhr.withCredentials = true;
    xhr.responseType = "json";
    xhr.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable) showProgress(0, `Envoi de la vidéo… ${Math.round((e.loaded / e.total) * 100)} %`);
    });
    xhr.addEventListener("load", () => {
      if (xhr.status === 401) window.location.replace("/login");
      const data = xhr.response || {};
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error(data.detail || "Erreur du serveur."));
    });
    xhr.addEventListener("error", () => reject(new Error("Envoi interrompu.")));
    xhr.send(body);
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function follow(jobId) {
  for (;;) {
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    if (job.status === "queued") {
      showProgress(0, job.position ? `En file d'attente (position ${job.position})…` : "En file d'attente…");
    } else if (job.status === "running") {
      showProgress(job.progress, job.message);
    } else if (job.status === "done") {
      showProgress(1, "Terminé !");
      return job;
    } else {
      throw new Error(job.message || "La conversion a échoué.");
    }
    await sleep(2000);
  }
}

function showResult(job) {
  const s = job.summary || {};
  $("result-title").textContent = `${s.title || "Pack"} : ${s.lines || 0} répliques`;
  const list = $("result-list");
  list.replaceChildren();
  for (const [name, count] of Object.entries(s.characters || {})) {
    const li = document.createElement("li");
    li.textContent = `${name} : ${count} répliques`;
    list.append(li);
  }
  $("download").href = `/api/jobs/${encodeURIComponent(job.id)}/download`;
  $("result-block").hidden = false;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  formError.hidden = true;
  $("result-block").hidden = true;

  const file = $("file").files[0];
  const url = $("url").value.trim();
  if (!file && !url) return showError("Choisis une vidéo ou colle un lien YouTube.");
  if (file && url) return showError("Choisis une vidéo ou un lien, pas les deux.");
  if (file && file.size > maxUploadBytes) return showError("Fichier trop volumineux.");

  const body = new FormData();
  if (file) body.append("file", file);
  else body.append("url", url);
  body.append("characters", $("characters").value);
  body.append("language", $("language").value);

  setBusy(true);
  showProgress(0, file ? "Envoi de la vidéo…" : "Envoi du lien…");
  try {
    const job = await upload(body);
    showResult(await follow(job.id));
  } catch (err) {
    $("progress-block").hidden = true;
    showError(err.message);
  } finally {
    setBusy(false);
  }
});

init().catch((err) => showError(err.message));
