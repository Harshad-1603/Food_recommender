const STORAGE_KEY = "nourishmatch_users_vercel_v1";
const SELECTED_KEY = "nourishmatch_selected_user_vercel_v1";
const MAX_USERS = 10;

const state = {
  health: null,
  users: loadStoredUsers(),
  selectedUserId: Number(localStorage.getItem(SELECTED_KEY)) || null,
  currentTab: "recommendations",
  selectedCuisines: new Set(["Indian"]),
};

const CUISINES = ["Indian", "Italian", "Asian", "Mexican", "Mediterranean", "American", "French", "Middle Eastern", "Thai", "Chinese"];
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

function loadStoredUsers() {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    return Array.isArray(value) ? value.slice(0, MAX_USERS) : [];
  } catch (_) { return []; }
}

function persistUsers() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state.users.slice(0, MAX_USERS)));
}

async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || body);
    } catch (_) {}
    throw new Error(detail);
  }
  return response.json();
}

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => element.classList.add("hidden"), 2600);
}

function setBusy(button, busy, text = "Working…") {
  if (!button) return;
  if (busy) {
    button.dataset.originalText = button.textContent;
    button.textContent = text;
    button.disabled = true;
  } else {
    button.textContent = button.dataset.originalText || button.textContent;
    button.disabled = false;
  }
}

async function waitForBackend() {
  const bootMessage = $("#bootMessage");
  const bootError = $("#bootError");
  bootMessage.textContent = "Checking the recommender API…";
  try {
    const health = await api("/health");
    state.health = health;
    if (health.status !== "ok") {
      throw new Error(health.error || "The backend reported a degraded status.");
    }
    const statusCard = $("#modelStatus");
    if (statusCard) {
      const title = statusCard.querySelector("strong");
      const subtitle = statusCard.querySelector("small");
      if (title) title.textContent = health.artifact_mode === "demo" ? "Demo model ready" : "Model ready";
      if (subtitle) subtitle.textContent = `${health.selected_model || "weighted_blending"} · ${health.artifact_mode || "project-export"}`;
    }
    return health;
  } catch (error) {
    bootMessage.textContent = "The API did not start correctly.";
    bootError.textContent = `${error.message}\n\nOpen /api/health on your Vercel URL for the exact diagnostic.`;
    bootError.classList.remove("hidden");
    throw error;
  }
}

function selectedUser() {
  return state.users.find((user) => Number(user.id) === Number(state.selectedUserId)) || null;
}

function renderUsers() {
  $("#userCounter").textContent = `${state.users.length} / ${MAX_USERS}`;
  $("#newUserButton").disabled = state.users.length >= MAX_USERS;
  $("#userList").innerHTML = state.users.map((user) => `
    <button class="user-item ${Number(user.id) === Number(state.selectedUserId) ? "active" : ""}" data-user-id="${user.id}">
      <span class="user-avatar">${escapeHtml(user.name.charAt(0).toUpperCase())}</span>
      <span><strong>${escapeHtml(user.name)}</strong><small>${escapeHtml(user.profile.health_goal || "Balanced")}</small></span>
    </button>`).join("");
  $$(".user-item").forEach((button) => button.addEventListener("click", () => selectUser(Number(button.dataset.userId))));
}

function selectUser(userId) {
  state.selectedUserId = userId;
  localStorage.setItem(SELECTED_KEY, String(userId));
  renderAppState();
  showTab("recommendations");
  loadRecommendations();
}

function renderAppState() {
  renderUsers();
  const user = selectedUser();
  const hasUser = Boolean(user);
  $("#emptyState").classList.toggle("hidden", hasUser);
  $("#tabs").classList.toggle("hidden", !hasUser);
  $("#activeUserPill").classList.toggle("hidden", !hasUser);
  if (user) {
    $("#activeUserPill").textContent = `👤 ${user.name}`;
    $("#pageTitle").textContent = `Healthy recipes for ${user.name}.`;
    $("#pageSubtitle").textContent = "Hybrid ranking shaped by taste, time, health goals and feedback.";
    renderProfilePanel();
  } else {
    $("#pageTitle").textContent = "Healthy recipes, chosen for you.";
    $("#pageSubtitle").textContent = "Create a profile to solve cold start and receive your Top-10 recipes.";
  }
}

function showTab(tab) {
  state.currentTab = tab;
  $$(".tab").forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
  ["recommendations", "saved", "profile"].forEach((name) => $(`#${name}View`).classList.toggle("hidden", name !== tab));
  if (tab === "saved") loadSaved();
  if (tab === "profile") renderProfilePanel();
}

function splitTerms(value) { return value.split(",").map((item) => item.trim()).filter(Boolean); }

function openProfileModal(user = null) {
  if (!user && state.users.length >= MAX_USERS) return toast(`Maximum ${MAX_USERS} users reached.`);
  $("#profileModal").classList.remove("hidden");
  $("#modalTitle").textContent = user ? "Edit health profile" : "Create your health profile";
  $("#editingUserId").value = user?.id || "";
  $("#name").value = user?.name || "";
  const profile = user?.profile || {};
  $("#diet").value = profile.diet || "No restriction";
  $("#healthGoal").value = profile.health_goal || "Balanced";
  $("#preferredIngredients").value = (profile.preferred_ingredients || []).join(", ");
  $("#avoidedIngredients").value = (profile.avoided_ingredients || []).join(", ");
  $("#maxMinutes").value = profile.max_minutes || 40;
  $("#maxMinutesValue").textContent = `${$("#maxMinutes").value} min`;
  $("#healthPriority").value = profile.health_priority ?? 35;
  $("#healthPriorityValue").textContent = `${$("#healthPriority").value}%`;
  $("#cookingSkill").value = profile.cooking_skill || "Intermediate";
  $("#spiceLevel").value = profile.spice_level || "Medium";
  state.selectedCuisines = new Set(profile.cuisines || ["Indian"]);
  renderCuisineChips();
}

function closeProfileModal() { $("#profileModal").classList.add("hidden"); }

function renderCuisineChips() {
  $("#cuisineChips").innerHTML = CUISINES.map((cuisine) => `
    <button type="button" class="cuisine-chip ${state.selectedCuisines.has(cuisine) ? "selected" : ""}" data-cuisine="${cuisine}">${cuisine}</button>
  `).join("");
  $$(".cuisine-chip").forEach((chip) => chip.addEventListener("click", () => {
    const cuisine = chip.dataset.cuisine;
    state.selectedCuisines.has(cuisine) ? state.selectedCuisines.delete(cuisine) : state.selectedCuisines.add(cuisine);
    renderCuisineChips();
  }));
}

function nextUserId() {
  return state.users.reduce((highest, user) => Math.max(highest, Number(user.id) || 0), 0) + 1;
}

async function submitProfile(event) {
  event.preventDefault();
  const editId = Number($("#editingUserId").value) || null;
  const name = $("#name").value.trim();
  if (!name) return toast("Please enter a name.");
  if (state.users.some((user) => user.name.toLowerCase() === name.toLowerCase() && Number(user.id) !== editId)) return toast("A profile with that name already exists.");
  const profile = {
    diet: $("#diet").value,
    health_goal: $("#healthGoal").value,
    cuisines: [...state.selectedCuisines],
    preferred_ingredients: splitTerms($("#preferredIngredients").value),
    avoided_ingredients: splitTerms($("#avoidedIngredients").value),
    max_minutes: Number($("#maxMinutes").value),
    cooking_skill: $("#cookingSkill").value,
    spice_level: $("#spiceLevel").value,
    health_priority: Number($("#healthPriority").value),
    dataset_user_id: null,
  };
  if (editId) {
    const user = state.users.find((item) => Number(item.id) === editId);
    user.name = name;
    user.profile = profile;
    user.updated_at = new Date().toISOString();
    state.selectedUserId = editId;
  } else {
    if (state.users.length >= MAX_USERS) return toast(`Maximum ${MAX_USERS} users reached.`);
    const id = nextUserId();
    state.users.push({ id, name, profile, feedback: [], created_at: new Date().toISOString(), updated_at: new Date().toISOString() });
    state.selectedUserId = id;
  }
  persistUsers();
  localStorage.setItem(SELECTED_KEY, String(state.selectedUserId));
  closeProfileModal();
  renderAppState();
  showTab("recommendations");
  toast(editId ? "Profile updated." : "Profile created.");
  await loadRecommendations();
}

function recipeEmoji(recipe) {
  const text = `${recipe.name || ""} ${recipe.tags || ""}`.toLowerCase();
  if (/salad|vegetable|vegan|green/.test(text)) return "🥗";
  if (/soup|stew|broth/.test(text)) return "🍲";
  if (/chicken|turkey/.test(text)) return "🍗";
  if (/fish|salmon|tuna|seafood/.test(text)) return "🐟";
  if (/cake|cookie|dessert|pie/.test(text)) return "🍰";
  if (/pasta|noodle/.test(text)) return "🍝";
  if (/rice|bowl/.test(text)) return "🍚";
  return "🍽️";
}

function renderRecipeCard(recipe, savedOnly = false) {
  const score = Math.round(Number(recipe.score || 0) * 100);
  const breakdown = recipe.score_breakdown || {};
  return `
    <article class="recipe-card" data-recipe-id="${recipe.recipe_id}">
      <div class="recipe-top">
        ${savedOnly ? `<span class="rank">${recipeEmoji(recipe)}</span>` : `<span class="rank">${recipe.rank}</span>`}
        <div><h3 class="recipe-title">${escapeHtml(recipe.name || "Recipe")}</h3><div class="metrics">
          <span class="metric">⏱ ${recipe.minutes ?? "—"} min</span>
          <span class="metric">🔥 ${recipe.calories ?? "—"} cal</span>
          <span class="metric">💪 ${recipe.protein ?? "—"} protein</span>
          ${savedOnly ? "" : `<span class="metric">Match ${score}%</span>`}
        </div></div>
      </div>
      ${recipe.reason ? `<div class="recipe-reason">✨ ${escapeHtml(recipe.reason)}</div>` : ""}
      <p class="recipe-text"><strong>Ingredients:</strong> ${escapeHtml(recipe.ingredients || "Not available")}</p>
      ${recipe.tags ? `<p class="recipe-text"><strong>Tags:</strong> ${escapeHtml(recipe.tags)}</p>` : ""}
      ${savedOnly ? "" : `<div class="card-actions">
        <button class="action-button" data-action="like">👍 Like</button>
        <button class="action-button" data-action="save">🔖 Save</button>
        <button class="action-button" data-action="dislike">👎 Skip</button>
        <button class="action-button" data-action="cooked">✅ Cooked</button>
      </div>
      <details><summary>Why this score?</summary><div class="score-grid">
        ${scoreBox("Hybrid", breakdown.final_hybrid)}${scoreBox("Taste", breakdown.content)}${scoreBox("CF", breakdown.collaborative_prior)}${scoreBox("Popular", breakdown.popularity)}${scoreBox("Health", breakdown.goal_nutrition)}
      </div></details>`}
    </article>`;
}

function scoreBox(label, value) { return `<div class="score-box"><small>${label}</small><strong>${Number(value || 0).toFixed(3)}</strong></div>`; }

async function loadRecommendations() {
  const user = selectedUser();
  if (!user) return;
  const grid = $("#recommendationGrid");
  grid.innerHTML = `<div class="loading-panel">Ranking recipes for ${escapeHtml(user.name)}…</div>`;
  setBusy($("#refreshButton"), true, "Generating…");
  try {
    const result = await api("/recommendations", {
      method: "POST",
      body: JSON.stringify({ user_id: user.id, profile: user.profile, feedback: user.feedback || [], top_k: 10 }),
    });
    $("#recommendationMeta").classList.remove("hidden");
    $("#recommendationMeta").innerHTML = `<span class="meta-pill">Cold-start profile</span><span class="meta-pill">${escapeHtml(result.model_name)}</span><span class="meta-pill">${escapeHtml(result.artifact_mode || "project-export")}</span><span class="meta-pill">${result.count} recipes</span>`;
    $("#recommendationNote").textContent = result.notes?.[0] || "Generated from the final hybrid recommender.";
    grid.innerHTML = result.recommendations.length ? result.recommendations.map((recipe) => renderRecipeCard(recipe)).join("") : `<div class="empty-panel">No recipes matched. Relax the profile restrictions.</div>`;
    bindFeedbackButtons();
  } catch (error) { grid.innerHTML = `<div class="empty-panel">${escapeHtml(error.message)}</div>`; }
  finally { setBusy($("#refreshButton"), false); }
}

function bindFeedbackButtons() {
  $$(".recipe-card .action-button").forEach((button) => button.addEventListener("click", async () => {
    const user = selectedUser();
    const recipeId = Number(button.closest(".recipe-card").dataset.recipeId);
    const action = button.dataset.action;
    user.feedback = (user.feedback || []).filter((item) => !(Number(item.recipe_id) === recipeId && item.action === action));
    user.feedback.push({ recipe_id: recipeId, action, created_at: new Date().toISOString() });
    persistUsers();
    toast(`Feedback saved: ${action}`);
    if (["dislike", "cooked"].includes(action)) await loadRecommendations();
  }));
}

async function loadSaved() {
  const user = selectedUser();
  if (!user) return;
  const grid = $("#savedGrid");
  grid.innerHTML = `<div class="loading-panel">Loading saved recipes…</div>`;
  try {
    const result = await api("/saved", { method: "POST", body: JSON.stringify({ feedback: user.feedback || [] }) });
    grid.innerHTML = result.recipes.length ? result.recipes.map((recipe) => renderRecipeCard(recipe, true)).join("") : `<div class="empty-panel">No saved recipes yet.</div>`;
  } catch (error) { grid.innerHTML = `<div class="empty-panel">${escapeHtml(error.message)}</div>`; }
}

function renderProfilePanel() {
  const user = selectedUser();
  if (!user) return;
  const p = user.profile;
  $("#profilePanel").innerHTML = `
    <h3>${escapeHtml(user.name)}</h3>
    <div class="profile-summary">
      ${summaryItem("Diet", p.diet)}${summaryItem("Goal", p.health_goal)}${summaryItem("Cuisines", (p.cuisines || []).join(", ") || "None")}${summaryItem("Maximum time", `${p.max_minutes} minutes`)}${summaryItem("Preferred", (p.preferred_ingredients || []).join(", ") || "None")}${summaryItem("Avoid", (p.avoided_ingredients || []).join(", ") || "None")}
    </div>
    <div class="profile-actions"><button id="editProfileButton" class="button primary">Edit profile</button><button id="deleteProfileButton" class="button danger">Delete user</button></div>`;
  $("#editProfileButton").addEventListener("click", () => openProfileModal(user));
  $("#deleteProfileButton").addEventListener("click", deleteSelectedUser);
}

function summaryItem(label, value) { return `<div class="summary-item"><small>${escapeHtml(label)}</small><strong>${escapeHtml(String(value))}</strong></div>`; }

function deleteSelectedUser() {
  const user = selectedUser();
  if (!user || !confirm(`Delete ${user.name} and all feedback saved in this browser?`)) return;
  state.users = state.users.filter((item) => Number(item.id) !== Number(user.id));
  state.selectedUserId = state.users[0]?.id || null;
  persistUsers();
  if (state.selectedUserId) localStorage.setItem(SELECTED_KEY, String(state.selectedUserId)); else localStorage.removeItem(SELECTED_KEY);
  renderAppState();
  toast("User deleted.");
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[char]);
}

function bindEvents() {
  $("#newUserButton").addEventListener("click", () => openProfileModal());
  $("#emptyCreateButton").addEventListener("click", () => openProfileModal());
  $$('[data-close-modal]').forEach((element) => element.addEventListener("click", closeProfileModal));
  $("#profileForm").addEventListener("submit", submitProfile);
  $("#maxMinutes").addEventListener("input", () => $("#maxMinutesValue").textContent = `${$("#maxMinutes").value} min`);
  $("#healthPriority").addEventListener("input", () => $("#healthPriorityValue").textContent = `${$("#healthPriority").value}%`);
  $$(".tab").forEach((button) => button.addEventListener("click", () => showTab(button.dataset.tab)));
  $("#refreshButton").addEventListener("click", loadRecommendations);
  $("#reloadSavedButton").addEventListener("click", loadSaved);
}

async function init() {
  bindEvents();
  renderCuisineChips();
  try {
    await waitForBackend();
    if (state.selectedUserId && !selectedUser()) state.selectedUserId = null;
    renderAppState();
    $("#boot").classList.add("hidden");
    if (selectedUser()) await loadRecommendations();
  } catch (_) {}
}

document.addEventListener("DOMContentLoaded", init);
