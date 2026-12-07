const $ = (id) => document.getElementById(id);

// GitHub Pages only serves these files, so there the UI uses the DAFY running on this computer.
const onPages = location.hostname.endsWith(".github.io");
const server = onPages ? "http://127.0.0.1:8692" : "";

let video = null; // details of the video on screen
let url = ""; // the link it came from
let lookup = 0; // increases with each lookup, so late answers are ignored
let job = null; // id of the running download
let attempt = 0; // increases when a download starts or is cancelled

async function api(path, method = "GET", data) {
  let response;
  try {
    response = await fetch(server + path, {
      method,
      headers: data && { "Content-Type": "application/json" },
      body: data && JSON.stringify(data),
    });
  } catch {
    throw Object.assign(new Error("Can’t connect to DAFY on this computer."), { offline: true });
  }
  const result = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "Something went wrong. Try again.");
  return result;
}

function say(text = "", isError = false) {
  $("message").textContent = text;
  $("message").classList.toggle("error", isError);
}

function sayError(error) {
  say(error.message, true);
  if (!error.offline) return;
  const help = document.createElement("a");
  help.href = "https://github.com/K-692/DAFY#run-it";
  help.textContent = "How to set it up";
  $("message").append(" ", help);
}

function duration(seconds) {
  const parts = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, Math.floor(seconds % 60)];
  if (!parts[0]) parts.shift();
  return parts.map((part, i) => (i ? String(part).padStart(2, "0") : part)).join(":");
}

function fileSize(bytes) {
  if (!bytes) return "";
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`;
}

// ---- Look up a link

async function load(link) {
  link = link.trim();
  if (link === url && video) return;
  clearTimeout(typing);
  const current = ++lookup;
  cancel();
  video = null;
  url = link;
  $("video").hidden = true;
  $("preview").replaceChildren();
  document.body.classList.remove("loaded");
  if (!link) return say();

  say("Finding the video…");
  try {
    const found = await api("/api/info", "POST", { url: link });
    if (current !== lookup) return;
    video = found;
    say();
    show();
  } catch (error) {
    if (current === lookup) sayError(error);
  }
}

function show() {
  $("title").textContent = video.title;
  $("byline").textContent = [video.channel, duration(video.duration)].filter(Boolean).join(" · ");
  showPreview();
  showOptions();
  $("video").hidden = false;
  document.body.classList.add("loaded");
}

function showPreview() {
  const image = new Image();
  image.alt = "";
  image.src = video.thumbnail;
  $("preview").replaceChildren(image);
  if (!video.embeddable) return;

  const play = document.createElement("button");
  play.type = "button";
  play.className = "play";
  play.ariaLabel = "Play preview";
  play.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3.5v17L21 12z"/></svg>';
  play.onclick = () => {
    const frame = document.createElement("iframe");
    frame.title = "Video preview";
    frame.allow = "autoplay; encrypted-media; fullscreen";
    frame.referrerPolicy = "strict-origin-when-cross-origin"; // YouTube refuses to play without it
    frame.src = `https://www.youtube-nocookie.com/embed/${video.id}?autoplay=1`;
    $("preview").replaceChildren(frame);
    frame.focus();
  };
  $("preview").append(play);
}

function showOptions() {
  const groups = Map.groupBy
    ? Map.groupBy(video.options, (option) => option.group)
    : video.options.reduce((map, o) => map.set(o.group, [...(map.get(o.group) || []), o]), new Map());

  $("options").replaceChildren(...[...groups].map(([name, options]) => {
    const group = document.createElement("fieldset");
    const legend = document.createElement("legend");
    legend.textContent = name;
    const choices = document.createElement("div");
    choices.className = "choices";
    choices.append(...options.map((option) => {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "radio";
      input.name = "option";
      input.value = option.id;
      input.disabled = !option.available;
      const text = document.createElement("span");
      text.textContent = option.label;
      if (!option.available) label.title = "Not available for this video";
      label.append(input, text);
      return label;
    }));
    group.append(legend, choices);
    return group;
  }));

  // Start on 1080p, or the best resolution below it.
  const usable = video.options.filter((option) => option.available);
  const videos = usable.filter((option) => option.group === "MP4");
  const start = videos.filter((o) => parseInt(o.id.slice(4)) <= 1080).pop() || videos[0] || usable[0];
  if (start) document.querySelector(`input[value="${start.id}"]`).checked = true;
  setBusy(false);
}

// ---- Download

const chosen = () => video.options.find((option) => option.id === $("video").elements.option.value);

function setBusy(busy, label = "", progress = 0) {
  const button = $("download");
  if (!busy) {
    const option = chosen();
    const size = option && fileSize(option.bytes);
    label = size ? `Download · about ${size}` : "Download";
  }
  $("download-label").textContent = label;
  button.classList.toggle("busy", busy);
  button.style.setProperty("--progress", progress);
  button.disabled = busy || !chosen();
  $("cancel").hidden = !busy;
  for (const option of video.options) {
    document.querySelector(`input[value="${option.id}"]`).disabled = busy || !option.available;
  }
}

async function download() {
  const current = ++attempt;
  const option = chosen().id;
  say();
  setBusy(true, "Starting…");
  try {
    const { id } = await api("/api/jobs", "POST", { url, option });
    if (current !== attempt) return void api(`/api/jobs/${id}`, "DELETE").catch(() => {});
    job = id;
    while (current === attempt) {
      const { state, progress, error } = await api(`/api/jobs/${id}`);
      if (current !== attempt) return;
      if (state === "error") throw new Error(error);
      if (state === "done") {
        job = null;
        location.href = `${server}/api/jobs/${id}/file`;
        setBusy(false);
        return say("Saved to your downloads.");
      }
      if (state === "downloading") setBusy(true, `Downloading ${Math.floor(progress * 100)}%`, progress);
      if (state === "converting") setBusy(true, "Finishing the file…", 1);
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
  } catch (error) {
    if (current !== attempt) return;
    job = null;
    setBusy(false);
    sayError(error);
  }
}

function cancel() {
  attempt++;
  if (job) api(`/api/jobs/${job}`, "DELETE").catch(() => {});
  job = null;
}

// ---- Events

$("link-form").onsubmit = (event) => {
  event.preventDefault();
  load($("link").value);
};

// Pasting or typing a whole link is enough; there is no button to press.
let typing;
$("link").oninput = (event) => {
  clearTimeout(typing);
  const instant = event.inputType?.startsWith("insertFrom") || !$("link").value;
  typing = setTimeout(() => load($("link").value), instant ? 0 : 700);
};
$("link").onfocus = () => $("link").select();

$("video").onchange = () => setBusy(false);
$("video").onsubmit = (event) => {
  event.preventDefault();
  download();
};
$("cancel").onclick = () => {
  cancel();
  setBusy(false);
  $("download").focus();
};

function accept(text) {
  const link = text.split("\n").find((line) => line && !line.startsWith("#"));
  if (!link) return;
  clearTimeout(typing);
  $("link").value = link.trim();
  load(link);
}

// Links can be pasted or dropped anywhere on the page.
document.addEventListener("paste", (event) => {
  if (event.target !== $("link")) accept(event.clipboardData.getData("text"));
});
document.addEventListener("dragover", (event) => {
  event.preventDefault();
  document.body.classList.add("dragging");
});
document.addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) document.body.classList.remove("dragging");
});
document.addEventListener("drop", (event) => {
  event.preventDefault();
  document.body.classList.remove("dragging");
  accept(event.dataTransfer.getData("text/uri-list") || event.dataTransfer.getData("text"));
});
