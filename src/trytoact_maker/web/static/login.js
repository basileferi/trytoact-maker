"use strict";

const form = document.getElementById("login-form");
const errorBox = document.getElementById("login-error");
const button = document.getElementById("login-button");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.hidden = true;
  button.disabled = true;
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: form.username.value.trim().toLowerCase(),
        password: form.password.value,
      }),
    });
    if (response.ok) {
      window.location.replace("/");
      return;
    }
    const data = await response.json().catch(() => ({}));
    errorBox.textContent = data.detail || "Connexion impossible.";
  } catch {
    errorBox.textContent = "Serveur injoignable.";
  }
  form.password.value = "";
  errorBox.hidden = false;
  button.disabled = false;
});
