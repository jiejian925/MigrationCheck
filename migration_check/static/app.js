const job = document.querySelector("#job");
const feedback = document.querySelector("#feedback");
const results = document.querySelector("#results");
let reportUrl;
const nonce = document.querySelector("[name=migration-nonce]").content;
const guidance = {
  ref: "Choose this to compare the values and occurrence counts in reference tables.",
  fact: "Choose this for transaction tables. Enter a shared date window or a WHERE condition on each side, then list the columns to sum.",
  sql: "Paste one SELECT query per side. Use the same column names or add a mapping in Comparison options.",
  file: "Choose one Excel or UTF-8 CSV export for each side. This mode runs without a database connection."
};
const endpoints = {
  teradata: ["Teradata server or gateway", "vantage.example.com", "443", "Use a TLS-enabled endpoint provided by your Teradata administrator."],
  redshift: ["Redshift endpoint", "cluster.example.us-east-1.redshift.amazonaws.com", "5439", "Copy the endpoint from your provisioned cluster or serverless workgroup."],
  snowflake: ["Snowflake account hostname", "org-account.snowflakecomputing.com", "", "Copy the account hostname from Snowflake connection details."],
  synapse: ["Dedicated SQL endpoint", "workspace.sql.azuresynapse.net", "1433", "Use the dedicated endpoint and enter the name of the SQL pool."],
  databricks: ["Workspace server hostname", "workspace.cloud.databricks.com", "", "Copy Server Hostname and HTTP Path from the SQL warehouse connection details."]
};
const signInHelp = {
  adc: "Use local Google credentials. This can include service account impersonation configured through Google ADC.",
  dsn: "The installed driver uses the endpoint, network, and sign-in settings in the DSN.",
  "snow-sso": "The Snowflake driver opens your organization’s identity provider in a browser.",
  "snow-mfa": "Use a Snowflake password only when allowed by your account policy. Follow any MFA prompt.",
  "snow-key": "Use an existing local PKCS#8 private key whose public key is registered with Snowflake.",
  entra: "Use your work email. The Microsoft driver opens the Entra sign-in flow.",
  "entra-service": "Use the app registration client ID and client secret for an identity granted access to this SQL pool.",
  "dbx-browser": "The Databricks driver opens workspace sign-in. The legacy driver uses the passphrase to encrypt its token cache.",
  "dbx-service": "Use the Databricks service principal’s application ID and Databricks OAuth secret.",
  "dbx-pat": "Use a workspace personal access token if the workspace allows it."
};

function review() {
  const mode = job.elements.mode.value;
  for (const card of job.querySelectorAll("[data-side]")) {
    const side = card.dataset.side;
    const field = suffix => job.elements[side + "_" + suffix];
    const label = side === "source" ? "source" : "target";
    let summary = mode === "file" ? field("file").files[0]?.name || "Choose a " + label + " file"
      : field("platform").selectedOptions[0]?.textContent.trim() || "Choose a platform";
    if (mode === "ref" || mode === "fact") summary += " · " + (field("table").value || "Enter a table");
    if (mode === "sql") summary += field("sql").value.trim() ? " · SELECT provided" : " · Enter a SELECT query";
    document.querySelector("#review-" + side).textContent = summary;
  }
  const start = job.elements.start.value;
  const end = job.elements.end.value;
  const filter = ["source", "target"].filter(side => job.elements[side + "_where"].value.trim());
  const scope = mode === "fact"
    ? ("Fact · " + (start && end && filter.length < 2 ? start + " to " + end + " (inclusive) · " : "")
      + (filter.length ? "Custom WHERE: " + filter.join(" and ") + " · " : "")
      + (job.elements.measures.value ? "Measures: " + job.elements.measures.value : "Enter the measures to sum") + " · ")
    : "";
  document.querySelector("#review-scope").textContent = scope + (job.elements.strict.checked ? "Strict comparison" : "Migration defaults");
}

function updateInputs() {
  const mode = job.elements.mode.value;
  document.querySelector("#mode-guidance").textContent = guidance[mode] || "";
  for (const field of job.querySelectorAll("[data-mode]")) {
    field.hidden = !field.dataset.mode.split(" ").includes(mode);
    for (const control of field.querySelectorAll("input,select,textarea")) {
      control.disabled = field.hidden;
    }
  }
  for (const card of job.querySelectorAll("[data-side]")) {
    const name = card.dataset.side;
    const field = suffix => job.elements[name + "_" + suffix];
    const platform = field("platform").value;
    const bigquery = platform === "bigquery";
    const connectionMode = bigquery ? "google" : field("connect_mode").value;
    const panels = {odbc: !bigquery, named: connectionMode !== "direct",
      direct: connectionMode === "direct", bigquery};
    for (const panel of card.querySelectorAll("[data-connect-panel]")) {
      panel.hidden = !panels[panel.dataset.connectPanel];
    }
    field("table").placeholder = field("platform").selectedOptions[0]?.dataset.example || "schema.table";
    const auth = field("authentication");
    for (const option of auth.options) {
      const allowedPlatform = option.dataset.platforms
        ? option.dataset.platforms.split(" ").includes(platform) : !bigquery;
      const allowedConnection = (!option.dataset.connectChoice || option.dataset.connectChoice === connectionMode)
        && !(option.value === "password" && platform === "snowflake" && connectionMode === "direct");
      option.hidden = option.disabled = !allowedPlatform || !allowedConnection;
    }
    if (!auth.selectedOptions[0] || auth.selectedOptions[0].disabled) {
      auth.value = Array.from(auth.options).find(option => !option.disabled)?.value || "";
    }
    if (!bigquery) {
      const [label, example, port, help] = endpoints[platform];
      card.querySelector(".host-label").textContent = label;
      field("host").placeholder = example;
      field("port").placeholder = port;
      card.querySelector(".endpoint-help").textContent = help;
    }
    card.querySelector(".connection-label").textContent = bigquery ? "Billing project ID" : "Windows ODBC data source (DSN)";
    card.querySelector(".connection-help").textContent = bigquery
      ? "The project that runs the query. Leave blank to use your credential’s default project."
      : "Enter the name you configured in Windows ODBC Data Sources (64-bit).";
    card.querySelector(".database-label").textContent = platform === "synapse" ? "Dedicated SQL pool name"
      : platform === "snowflake" ? "Database (optional)" : "Database";
    card.querySelector(".user-label").textContent = auth.value === "entra" ? "Microsoft Entra email" : "Database user ID";
    card.querySelector(".token-label").textContent = auth.value === "dbx-pat" ? "Personal access token" : "Client secret";
    const help = card.querySelector(".auth-help");
    help.textContent = signInHelp[auth.value] || "";
    help.hidden = !help.textContent;
    for (const element of card.querySelectorAll("[data-platforms]:not(option)")) {
      element.hidden = !element.dataset.platforms.split(" ").includes(platform);
    }
    for (const group of card.querySelectorAll("[data-auth]")) {
      group.hidden = !group.dataset.auth.split(" ").includes(auth.value);
    }
    for (const control of card.querySelectorAll("[data-connection-section] :is(input,select)")) {
      control.disabled = control.closest("[hidden]") !== null;
    }
    card.querySelector(".clear-credentials").hidden =
      !Array.from(card.querySelectorAll("[data-credential]")).some(control => !control.disabled);
  }
  review();
}

function message(text, error = false) {
  feedback.textContent = text;
  feedback.hidden = false;
  feedback.classList.toggle("error", error);
  if (error) feedback.focus();
}

function download(data, filename) {
  const url = URL.createObjectURL(data);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}

function addRow(list, values) {
  const row = document.createElement("tr");
  for (const value of values) {
    const column = document.createElement("td");
    column.textContent = value ?? "—";
    row.append(column);
  }
  list.append(row);
}

async function run(kind = "validation") {
  const offline = kind === "offline";
  const demo = kind === "demo";
  const runButton = document.querySelector("#run");
  const demoButton = document.querySelector("#demo");
  const offlineButton = document.querySelector("#offline");
  runButton.disabled = demoButton.disabled = offlineButton.disabled = true;
  results.hidden = true;
  message(offline ? "Running synthetic platform checks locally…" : "Running validation…");
  try {
    const body = (offline || demo) ? new FormData() : new FormData(job);
    if (demo) {
      body.set("mode", "file");
      body.set("demo", "yes");
    }
    const response = await fetch(offline ? "/offline" : "/compare", {
      method: "POST", body,
      headers: {"X-Migration-Nonce": nonce}
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || (response.status === 413 ? "The combined files exceed 48 MiB." : "The validation request could not complete."));
    }
    feedback.hidden = true;
    results.hidden = false;
    document.querySelector("#result-title").textContent = data.status;
    document.querySelector("#stats").textContent = offline
      ? (data.scenario_count - data.failure_count) + " of " + data.scenario_count + " scenarios passed across "
        + data.checks.length + " platform directions. Synthetic data only."
      : "Source: " + data.rows[0] + " rows · Target: " + data.rows[1] + " rows · " + data.profile
        + " · " + data.difference_count + " difference entries";
    document.querySelector("#check-label").textContent = offline ? "Platform direction" : "Check";
    document.querySelector("#check-left").textContent = offline ? "Scenarios" : "Source";
    document.querySelector("#check-right").textContent = offline ? "Passed" : "Target";
    document.querySelector("#check-delta").hidden = offline;
    const list = document.querySelector("#checks");
    list.replaceChildren();
    for (const [name, left, right, pass, delta] of data.checks) {
      addRow(list, offline ? [name, left, right, pass ? "Pass" : "Failure"]
        : [name, left, right, pass ? "Match" : "Difference", delta ?? ""]);
    }
    const details = document.querySelector("#details");
    details.replaceChildren();
    for (const row of data.details) addRow(details, row);
    document.querySelector("#detail-section").hidden = !data.details.length;
    if (reportUrl) URL.revokeObjectURL(reportUrl);
    reportUrl = URL.createObjectURL(new Blob(
      [Uint8Array.from(atob(data.report), byte => byte.charCodeAt(0))],
      {type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    ));
    const reportLink = document.querySelector("#report");
    reportLink.href = reportUrl;
    reportLink.download = offline ? "offline-platform-checks.xlsx" : "migration-report.xlsx";
    results.scrollIntoView({block: "nearest"});
  } catch (error) {
    message(error.message, true);
  } finally {
    runButton.disabled = demoButton.disabled = offlineButton.disabled = false;
  }
}

for (const card of job.querySelectorAll("[data-side]")) {
  const side = card.dataset.side;
  const status = card.querySelector(".connection-status");
  const button = card.querySelector(".test-connection");
  const credentialFields = Array.from(card.querySelectorAll("[data-credential]"));
  let revision = 0;
  function invalidate() {
    revision++;
    status.hidden = true;
  }
  card.addEventListener("input", event => {
    if (event.target.closest("[data-connection-section]")) invalidate();
  });
  card.addEventListener("change", event => {
    if (["platform", "authentication", "connect_mode"].some(name => event.target.name === side + "_" + name)) {
      for (const field of credentialFields) field.value = "";
      if (event.target.name === side + "_platform" && job.elements[side + "_connect_mode"].value === "direct") {
        const defaults = {bigquery: "adc", teradata: "password", redshift: "password",
          snowflake: "snow-sso", synapse: "entra", databricks: "dbx-browser"};
        job.elements[side + "_authentication"].value = defaults[event.target.value];
      }
      invalidate();
    }
  });
  card.querySelector(".clear-credentials").addEventListener("click", () => {
    for (const field of credentialFields) field.value = "";
    invalidate();
    status.textContent = "Credentials cleared.";
    status.dataset.state = "info";
    status.hidden = false;
  });
  button.addEventListener("click", async () => {
    const runRevision = revision;
    const body = new FormData();
    body.set("side", side);
    for (const field of card.querySelectorAll("[data-connection-section] :is(input,select)")) {
      if (!field.disabled && field.type !== "file") body.set(field.name, field.value);
      if (!field.disabled && field.type === "file" && field.files[0]) body.set(field.name, field.files[0]);
    }
    button.disabled = true;
    status.textContent = "Testing connection…";
    status.dataset.state = "info";
    status.hidden = false;
    try {
      const response = await fetch("/check-connection", {method: "POST", body, headers: {"X-Migration-Nonce": nonce}});
      const data = await response.json().catch(() => ({}));
      if (revision === runRevision) {
        status.textContent = response.ok ? data.message : data.error || "The connection could not be tested.";
        status.dataset.state = response.ok ? "success" : "error";
      }
    } catch {
      if (revision === runRevision) {
        status.textContent = "The local app could not complete the connection test.";
        status.dataset.state = "error";
      }
    } finally {
      button.disabled = false;
    }
  });
}

job.addEventListener("input", review);
job.addEventListener("change", updateInputs);
job.addEventListener("submit", event => { event.preventDefault(); run(); });
document.querySelector("#open-tutorial").addEventListener("click", () => {
  document.querySelector("#tutorial").open = true;
});
document.querySelector("#open-connection-guide").addEventListener("click", () => {
  document.querySelector("#connection-guide").open = true;
});
document.querySelector("#demo").addEventListener("click", () => run("demo"));
document.querySelector("#offline").addEventListener("click", () => run("offline"));
document.querySelector("#save").addEventListener("click", () => {
  const credentials = new Set([...job.querySelectorAll("[data-credential], [data-private]")].map(field => field.name));
  const fields = Object.fromEntries([...new FormData(job)].filter(([name, item]) =>
    typeof item === "string" && !credentials.has(name) && !(name.endsWith("_host") && /[@?#]/.test(item))
  ));
  download(new Blob([JSON.stringify(fields, null, 2)], {type: "application/json"}), "migration-config.json");
});
document.querySelector("#load").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    const settings = JSON.parse(await file.text());
    if (!settings || typeof settings !== "object" || Array.isArray(settings)) {
      throw new Error("The configuration needs to be a JSON object.");
    }
    for (const field of job.elements) {
      if (field.type === "file" || field.matches("[data-credential], [data-private]")) {
        field.value = "";
        field.dispatchEvent(new Event("input", {bubbles: true}));
        continue;
      }
      if (!field.name || ["submit", "button"].includes(field.type)) continue;
      const value = settings[field.name];
      if (field.type === "checkbox") field.checked = value === "on" || value === true;
      else if (field.type === "radio") field.checked = field.value === (value || "file");
      else if (["rules", "mapping"].includes(field.name) && value && typeof value === "object") {
        field.value = JSON.stringify(value);
      }
      else if (field.type === "number" && typeof value === "number") field.value = String(value);
      else if (typeof value === "string") field.value = value;
      else if (field.name.endsWith("_connect_mode")) field.value = "dsn";
      else if (field.tagName === "SELECT") field.selectedIndex = 0;
      else field.value = "";
    }
    updateInputs();
    results.hidden = true;
    message("Configuration loaded. Re-enter any database credentials or select the input files.");
  } catch (error) {
    message("Could not load the configuration. " + error.message, true);
  }
  event.target.value = "";
});
updateInputs();
