const night = document.querySelector("#night");
const menu = document.querySelector("#menu");
const links = document.querySelector("#links");
const theme = document.querySelector('meta[name="theme-color"]');

function setNight(enabled) {
  document.documentElement.classList.toggle("night", enabled);
  night.setAttribute("aria-pressed", String(enabled));
  night.title = enabled ? "Return to daylight" : "Take the night train";
  theme.content = enabled ? "#112639" : "#fcf5e7";
}

night.hidden = false;
night.addEventListener("click", () => {
  const enabled = !document.documentElement.classList.contains("night");
  setNight(enabled);
  try { localStorage.setItem("night", String(enabled)); } catch { /* Session only. */ }
});
try { setNight(localStorage.getItem("night") === "true"); } catch { /* Keep daylight. */ }

function setMenu(open) {
  links.classList.toggle("expanded", open);
  menu.setAttribute("aria-expanded", String(open));
}

menu.hidden = false;
document.documentElement.classList.add("js");
menu.addEventListener("click", () => setMenu(!links.classList.contains("expanded")));
document.addEventListener("click", event => {
  if (!menu.contains(event.target)) setMenu(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && links.classList.contains("expanded")) {
    setMenu(false);
    menu.focus();
  }
});

// The two synthetic exports are shown with column order, case and spaces already aligned.
const [source, target] = [...document.querySelectorAll(".tables tbody")].map(body => [...body.rows]);
const controls = document.querySelector(".switch");
const result = document.querySelector(".result");
const key = row => JSON.stringify([...row.cells].map(cell => cell.textContent));
const remaining = [...target];
const differences = source.filter(row => {
  const index = remaining.findIndex(other => key(other) === key(row));
  if (index === -1) return true;
  remaining.splice(index, 1);
  return false;
}).concat(remaining);

controls.hidden = false;
controls.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button) return;
  const full = button.dataset.check === "rows";
  for (const item of controls.children) item.setAttribute("aria-pressed", String(item === button));
  for (const row of differences) row.classList.toggle("changed", full);
  result.classList.toggle("changed", full);
  result.querySelector("strong").textContent = full ? "Differences found" : "Row counts match";
  result.querySelector("p").textContent = full
    ? "0002 lost a duplicate, 0003 moved from East to South, and 0004 is new."
    : "Both exports contain four rows. The values haven’t been checked yet.";
});
