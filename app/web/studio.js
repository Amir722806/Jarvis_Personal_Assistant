// The pages from Research to Publishing: topic, angle, script, slides, MP4, your check, the package for YouTube.
// It uses $, toast, problem, showPage, showWaiting and showToday from index.html.

let videos = [];         // Your projects, newest first.
let job = null;          // What the agents do right now.
let chosen = null;       // The id of the open project.
let drawn = "";          // What the pages show now, so your typing is not lost when nothing has changed.
let edited = false;      // You changed the script and did not save it yet.
let checkTimer = null;

const VIDEO_STATUS = { idea: "Idea", research: "Research tayyar", script: "Script check karein", media: "Script manzoor", video: "Video check karein", approved: "Upload karein", published: "YouTube par" };
const CHECKED = ["media", "video", "approved", "published"];  // The script has your Yes.
const VIDEO_CHECKS = ["Facts aur code maine khud check kiye", "Pictures aur clips istemal karne ki ijazat hai", "Poori video dekhi: awaaz aur subtitles theek hain", "Title aur thumbnail wohi dikhate hain jo video mein hai"];
const SCRIPT_CHECKS = ["Facts aur code maine khud check kiye", "Is mein meri apni baat ya misaal hai", "Title wohi kehta hai jo video mein hai"];

// Make an element: make("b", "Hello", "big"). The text is never read as HTML, so text from websites is safe.
function make(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;
  if (text) element.dir = "auto";
  return element;
}

function makeButton(text, action, className = "chip") {
  const button = make("button", text, className);
  button.type = "button";
  button.onclick = action;
  return button;
}

// A panel with a heading.
function makeSection(title, ...content) {
  const section = make("div", "", "section hud");
  section.append(make("h3", title), ...content);
  return section;
}

function makeLink(text, address) {
  const link = make("a", text);
  if (/^https:\/\//.test(address)) link.href = address;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

const currentVideo = () => videos.find(video => video.id === chosen);

// Send something to the server. Returns the answer, or null after showing the problem.
async function videoRequest(address, method = "POST", body = null) {
  try {
    const response = await fetch("/api/videos" + address, {
      method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body),
    });
    if (response.ok) return await response.json();
    videoMessage(await problem(response, "Ye nahi ho saka."));
  } catch {
    videoMessage("JARVIS is not running.");
  }
  return null;
}

// A message at the top of all video pages.
function videoMessage(text) {
  document.querySelectorAll(".video-message").forEach(box => { box.textContent = text; box.hidden = !text; });
}

// Get the projects. While the agents work, look again every 2 seconds.
async function loadVideos() {
  clearTimeout(checkTimer);
  try {
    const data = await (await fetch("/api/videos")).json();
    const finished = job && !data.job;
    videos = data.videos;
    job = data.job;
    if (job && !currentVideo()) chosen = job.id;
    if (!currentVideo()) chosen = videos[0]?.id ?? null;
    if (finished && currentVideo()?.error) videoMessage(currentVideo().error);
  } catch {}
  showJob();
  showVideos();
  showWaiting();
  showToday();
  if (job) checkTimer = setTimeout(loadVideos, 2000);
}

// The progress bar on all video pages.
function showJob() {
  document.querySelectorAll(".job").forEach(box => {
    box.hidden = !job;
    if (!job) return;
    box.querySelector("span").textContent = `${job.step}...`;
    const bar = box.querySelector("progress");
    if (job.total) { bar.max = job.total; bar.value = job.done; } else bar.removeAttribute("value");
  });
  document.querySelectorAll(".needs-quiet").forEach(button => button.disabled = !!job);
}

// Draw the pages again, but only when something has changed and you are not in the middle of editing.
function showVideos() {
  const now = JSON.stringify([videos, chosen, job?.id]);
  if (now === drawn || edited) return;
  drawn = now;
  showVideoList();
  showResearch();
  showScript();
  showPictures();
  showMovie();
  showCheck();
  showPublishing();
  showJob();
}

function openVideo(id) {
  if (edited && id !== chosen) return videoMessage("Pehle apni tabdeeliyan save karein, ya Undo dabayein.");
  chosen = id;
  videoMessage("");
  showVideos();
}

function showVideoList() {
  document.querySelectorAll(".video-list").forEach(list => {
    list.replaceChildren(...videos.map(video => {
      const button = makeButton("", () => openVideo(video.id));
      button.setAttribute("aria-pressed", video.id === chosen);
      button.append(make("span", video.topic), make("small", `${video.minutes} min · ${VIDEO_STATUS[video.status]}`));
      return button;
    }));
    if (!videos.length) list.append(make("p", "Abhi koi video project nahi. Upar topic likhein.", "note"));
  });
}

// Research page: the 3 angles first, then the facts with links, searches and questions.
function showResearch() {
  const video = currentVideo(), box = $("research-result");
  if (!video) return box.replaceChildren();
  const tools = make("div", "", "tool-row");
  tools.append(makeButton(video.research ? "Research dobara karein" : "Research shuru karein", event => {
    if (video.scenes.length && !confirmTwice(event.target, "Script mit jayegi. Phir dabayein")) return;
    work(`/${video.id}/research`);
  }, "chip needs-quiet"), makeButton("Folder kholein", () => videoRequest(`/${video.id}/open`)),
  makeButton("Project delete karein", event => {
    if (confirmTwice(event.target, "Pakka? Phir dabayein")) removeVideo(video.id);
  }, "chip needs-quiet"));
  if (!video.research) return box.replaceChildren(make("p", video.error || "Research abhi nahi hui.", "note"), tools);

  const angles = make("div", "", "angles");
  video.research.angles.forEach((angle, number) => {
    const card = make("div", "", "angle" + (video.angle?.title === angle.title ? " picked" : ""));
    card.append(make("b", angle.title), make("p", angle.angle), makeButton("Is par script likho", event => {
      if (video.scenes.length && !confirmTwice(event.target, "Purani script mit jayegi. Phir dabayein")) return;
      startScript(video.id, number);
    }, "chip needs-quiet"));
    angles.append(card);
  });
  const facts = make("ul", "", "plain");
  facts.append(...video.research.facts.map(fact => {
    const item = make("li", fact.text + " ");
    item.append(makeLink(fact.source, fact.link));
    return item;
  }));
  const searches = make("p", video.research.searches.join(" · ") || "Kuch nahi mila.", "note");
  const questions = make("ul", "", "plain");
  questions.append(...video.research.questions.map(question => {
    const item = make("li");
    item.append(makeLink(question.title, question.link));
    return item;
  }));
  box.replaceChildren(
    makeSection("Ek angle chunein", angles),
    makeSection("Facts (Wikipedia se, lafz ba lafz)", video.research.facts.length ? facts
      : make("p", "Is topic par koi article nahi mila. Script ke facts khud zaroor check karein.", "note")),
    makeSection("Log YouTube par kya dhoondte hain", searches),
    ...(video.research.questions.length ? [makeSection("Log kya poochte hain (Stack Overflow)", questions)] : []),
    tools);
}

// A button that must be pressed twice before something is deleted.
function confirmTwice(button, question) {
  if (button.dataset.sure) return true;
  const before = button.textContent;
  button.dataset.sure = "yes";
  button.textContent = question;
  setTimeout(() => { delete button.dataset.sure; button.textContent = before; }, 4000);
  return false;
}

// Content page: every scene with its words and picture, then title, description and tags.
function showScript() {
  const video = currentVideo(), box = $("script-result");
  if (!video) return box.replaceChildren();
  const working = job?.id === video.id;
  if (!video.scenes.length) {
    const parts = [make("p", video.error || (working ? "JARVIS kaam kar raha hai..." : video.angle ? "Script abhi nahi bani."
      : "Pehle Research page par ek angle chunein."), "note")];
    if (video.angle && !working) parts.push(makeButton("Script likho", () => startScript(video.id), "chip needs-quiet"));
    return box.replaceChildren(...parts);
  }
  const scenes = video.scenes.map((scene, number) => sceneCard(video, scene, number, working));
  const parts = [make("h3", video.angle.title, "script-title"), ...scenes];
  if (video.wish) parts.unshift(make("p", `Aap ne video par No kaha: ${video.wish}`, "note"));
  if (video.upload) {
    parts.push(uploadCard(video.upload, working), checkCard(video, working));
  } else if (!working) {
    parts.push(make("p", video.error || "Script adhoori hai.", "note"),
               makeButton("Wahin se aage likho", () => startScript(video.id), "chip needs-quiet"));
  }
  box.replaceChildren(...parts);
  box.querySelectorAll("textarea").forEach(fitHeight);
}

// A text box with a label. Typing in it means there is something to save.
function field(label, value, name, locked) {
  const wrap = make("label", "", "field"), input = make("textarea");
  input.value = value;
  input.dir = "auto";
  input.dataset.field = name;
  input.readOnly = locked;
  input.oninput = () => { edited = true; showEdited(); fitHeight(input); };
  wrap.append(make("small", label), input);
  return wrap;
}

function fitHeight(input) {
  if (!input.scrollHeight) return;  // The page is hidden. showPage calls this again.
  input.style.height = "auto";
  input.style.height = input.scrollHeight + 2 + "px";
}

function sceneCard(video, scene, number, working) {
  const card = makeSection(`${number + 1}. ${scene.kind}`, field("Bolne ki line", scene.say, "say", working),
                           ...(scene.roman ? [make("p", scene.roman, "note")] : []), field("Screen par", scene.show, "show", working));
  card.classList.add("scene");
  const wish = make("input");
  wish.placeholder = "Kya badlun? Jaise: chhota karo, cricket ki misaal do";
  wish.maxLength = 300;
  wish.dir = "auto";
  const row = make("div", "", "wish");
  row.append(wish, makeButton("Dobara likho", () => {
    if (edited) return videoMessage("Pehle apni tabdeeliyan save karein.");
    work(`/${video.id}/scenes/${number}`, { wish: wish.value.trim() });
  }, "chip needs-quiet"));
  card.append(row);
  return card;
}

function uploadCard(upload, working) {
  const card = makeSection("YouTube ke liye", field("Title (100 huroof tak)", upload.title, "title", working),
    field("Description", upload.description, "description", working),
    field("Tags (comma se alag)", upload.tags.join(", "), "tags", working),
    field("Pinned comment", upload.comment, "comment", working));
  card.id = "upload-card";
  return card;
}

// The first check of the plan: you read the script and correct the facts before pictures and voice are made.
function checkCard(video, working) {
  if (CHECKED.includes(video.status)) {
    return makeSection("Pehla check", make("p", "Script manzoor ho gayi.", "note"), ...(video.status === "published" ? [] : [videoButton(video)]));
  }
  const button = makeButton("Script theek hai", async () => {
    if (edited) return videoMessage("Pehle apni tabdeeliyan save karein.");
    if (await videoRequest(`/${video.id}/approve`)) loadVideos();
  }, "chip");
  button.disabled = true;
  const boxes = SCRIPT_CHECKS.map(text => {
    const label = make("label", "", "check"), box = make("input");
    box.type = "checkbox";
    box.disabled = working;
    box.onchange = () => button.disabled = !!card.querySelectorAll("input:not(:checked)").length;
    label.append(box, make("span", text));
    return label;
  });
  const card = makeSection("Pehla check", ...boxes, button);
  return card;
}

// Start the MP4, then show the Videos page.
function videoButton(video) {
  return makeButton(["video", "approved"].includes(video.status) ? "Video dobara banao" : "Video banao", async () => {
    if (edited) return videoMessage("Pehle apni tabdeeliyan save karein.");
    videoMessage("");
    if (!await videoRequest(`/${video.id}/video`)) return;
    showPage("videos");
    loadVideos();
  }, "chip needs-quiet");
}

// The address of a finished file. The time in it makes the browser load a new version.
const madeFile = (video, name) => `/api/videos/${video.id}/files/${name}?made=${encodeURIComponent(video.video.made)}`;

const FOR_LATER = "Pehle Content page par script parh kar \"Script theek hai\" dabayein.";

// Pictures page: the thumbnail and the slide of every scene.
function showPictures() {
  const video = currentVideo(), box = $("pictures-result");
  if (!video) return box.replaceChildren();
  const own = makeSection("Apni pictures", make("p", "Kisi scene mein apni picture dikhani ho to folder kholein aur us mein picture ko scene ka number dein, jaise 3.jpg ya 3.png. Phir video dobara banayein. Sirf wo pictures lagayein jin ki ijazat ho.", "note"),
    makeButton("Pictures ka folder kholein", () => videoRequest(`/${video.id}/open?place=pictures`)));
  if (!video.video) return box.replaceChildren(make("p", "Slides video ke saath banti hain. " + (video.status === "media" ? "Videos page par \"Video banao\" dabayein." : FOR_LATER), "note"), own);
  const picture = (name, text) => {
    const figure = make("figure"), image = make("img");
    image.src = madeFile(video, name);
    image.alt = text;
    image.loading = "lazy";
    figure.append(image, make("figcaption", text));
    return figure;
  };
  const shots = make("div", "", "shots");
  shots.append(picture("thumbnail.jpg", "Thumbnail"), ...video.scenes.map((scene, number) =>
    picture(`slides/${String(number + 1).padStart(2, "0")}.jpg`, `${number + 1}. ${scene.kind}`)));
  box.replaceChildren(makeSection("Slides", shots), own);
}

function moviePlayer(video) {
  const player = make("video");
  player.controls = true;
  player.preload = "metadata";
  player.poster = madeFile(video, "thumbnail.jpg");
  player.src = madeFile(video, "video.mp4");
  return player;
}

// Videos page: watch the MP4, or make it.
function showMovie() {
  const video = currentVideo(), box = $("video-result");
  if (!video) return box.replaceChildren();
  const parts = [];
  if (video.error) parts.push(make("p", video.error, "note"));
  if (video.video) {
    const made = video.video;
    const length = `${Math.floor(made.seconds / 60)}:${String(made.seconds % 60).padStart(2, "0")}`;
    const voice = made.voice === "piper" ? "Piper (internet nahi tha)" : made.voice.replace(/^.*-|Neural$/g, "");
    parts.push(makeSection(video.topic, moviePlayer(video), make("p", `Lambai ${length} · Awaaz: ${voice}`, "note")));
    if (!["video", "approved", "published"].includes(video.status)) parts.push(make("p", "Ye purani video hai: us ke baad script badli hai.", "note"));
  }
  const tools = make("div", "", "tool-row");
  if (video.status === "video") tools.append(makeButton("Doosra check karein", () => showPage("approval")));
  if (video.status === "published") parts.push(make("p", "Ye video YouTube par hai.", "note"));
  else if (CHECKED.includes(video.status)) tools.append(videoButton(video));
  else parts.push(make("p", FOR_LATER, "note"));
  if (video.scenes.length) tools.append(makeButton("Folder kholein", () => videoRequest(`/${video.id}/open`)));
  parts.push(tools);
  box.replaceChildren(...parts);
}

// A line with a box to tick or a round one to choose. `changed` is called after every click.
function tick(text, changed, group = "") {
  const label = make("label", "", "check"), box = make("input");
  box.type = group ? "radio" : "checkbox";
  box.name = group;
  box.onchange = changed;
  label.append(box, make("span", text));
  return label;
}

// Approval page: the second check of the plan. Watch the video, then Yes, No, or change one scene.
function showCheck() {
  const video = currentVideo(), box = $("check-result");
  if (!video) return box.replaceChildren();
  if (video.status !== "video") {
    const text = { approved: "Aap ne Yes kar diya. Package Publishing page par hai.", published: "Ye video YouTube par hai." }[video.status];
    return box.replaceChildren(make("p", text || "Is project ki video abhi tayyar nahi.", "note"));
  }
  const decide = async (body, page) => {
    if (edited) return videoMessage("Pehle Content page par apni tabdeeliyan save karein.");
    videoMessage("");
    if (!await videoRequest(`/${video.id}/decision`, "POST", body)) return;
    if (page) showPage(page);
    loadVideos();
  };

  const yes = makeButton("Yes, upload package banao", () => decide({ answer: "yes", checked: true, ai_label: label.querySelector("input").checked }, "publishing"), "chip needs-quiet");
  const allowYes = () => { yes.hidden = !!list.querySelectorAll("input[type=checkbox]:not(:checked)").length || !list.querySelector("input[type=radio]:checked"); hint.hidden = !yes.hidden; };
  const hint = make("p", "Sab khane tick karein aur AI wala jawab chunein, phir Yes ka button aayega.", "note");
  const label = tick("Haan: video mein AI se bani aisi cheez hai jo asli lagti hai", allowYes, "ai-label");
  const list = makeSection("Check list", ...VIDEO_CHECKS.map(text => tick(text, allowYes)),
    make("p", "YouTube ka sawal 'AI use': kya video mein AI se bani aisi cheez hai jo dekhne wale ko asli lage, jaise asli insaan, jagah ya waqia, ya AI music? Script, title aur captions mein AI ki madad batana zaroori nahi. AI awaaz ka zikr rules mein saaf nahi, is liye shak ho to Haan chunein: is se video ki kamai ya pohanch kam nahi hoti.", "note"),
    label, tick("Nahi", allowYes, "ai-label"), hint, yes);
  allowYes();

  const scene = make("select"), wish = make("input");
  scene.setAttribute("aria-label", "Scene");
  scene.append(...video.scenes.map((one, number) => Object.assign(make("option", `${number + 1}. ${one.kind}`), { value: number })));
  wish.placeholder = "Kya badlun? Jaise: misaal aasan karo";
  wish.maxLength = 300;
  wish.dir = "auto";
  const row = make("div", "", "wish");
  row.append(scene, wish, makeButton("Yeh badlo", () => {
    if (!wish.value.trim()) return videoMessage("Pehle likhein ke kya badalna hai.");
    decide({ answer: "change", scene: +scene.value, comment: wish.value.trim() }, "content");
  }, "chip needs-quiet"));
  const reason = make("input"), noRow = make("div", "", "wish");
  reason.placeholder = "Wajah (marzi ho to)";
  reason.maxLength = 300;
  reason.dir = "auto";
  noRow.append(reason, makeButton("No", () => decide({ answer: "no", comment: reason.value.trim() }, "content"), "chip needs-quiet"));
  box.replaceChildren(makeSection(video.upload.title, moviePlayer(video)), list,
    makeSection("Yeh badlo", make("p", "AI ek scene dobara likhega. Phir script check karein aur video dobara banayein; baqi scenes ki awaaz dobara nahi banti.", "note"), row),
    makeSection("No", make("p", "Script Content page par wapas jayegi, taake aap khud theek karein. Kuch delete nahi hota.", "note"), noRow));
}

// A text for YouTube with a "Copy" button.
function copyBox(label, text) {
  const section = makeSection(label, make("p", text, "copy-text"));
  section.append(makeButton("Copy", async event => {
    const button = event.target;
    try { await navigator.clipboard.writeText(text); button.textContent = "Copy ho gaya"; }
    catch { button.textContent = "Text khud select karein"; }
    setTimeout(() => button.textContent = "Copy", 2000);
  }));
  return section;
}

// Publishing page: the package, the steps, and the link after your upload.
function showPublishing() {
  const video = currentVideo(), box = $("publish-result");
  if (!video) return box.replaceChildren();
  if (!["approved", "published"].includes(video.status)) {
    return box.replaceChildren(make("p", video.status === "video" ? "Pehle Approval page par video dekh kar Yes karein." : "Is project ki video abhi manzoor nahi hui.", "note"));
  }
  const save = async link => { videoMessage(""); if (await videoRequest(`/${video.id}/published`, "POST", { link })) loadVideos(); };
  const link = make("input"), row = make("div", "", "wish");
  link.placeholder = "https://youtu.be/...";
  link.setAttribute("aria-label", "YouTube link");
  link.value = video.youtube?.link || "";
  link.maxLength = 300;
  row.append(link, makeButton(video.youtube ? "Link badlo" : "Upload ho gaya", () => link.value.trim() ? save(link.value.trim()) : videoMessage("Pehle video ka YouTube link paste karein.")));
  const done = makeSection("YouTube link", ...(video.youtube ? [makeLink(video.youtube.link, video.youtube.link), make("p", `Upload: ${video.youtube.date}. Memory ke "Kaam ka record" mein likh diya.`, "note")]
    : [make("p", "Upload ke baad video ka link yahan paste karein. JARVIS yaad rakhega ke kaunsi video kab lagi.", "note")]), row);
  if (video.youtube) done.append(makeButton("Link hatao", event => { if (confirmTwice(event.target, "Pakka? Phir dabayein")) save(""); }));
  if (video.status === "published") return box.replaceChildren(done);

  const list = make("ol", "", "plain"), tools = make("div", "", "tool-row"), studio = makeLink("YouTube Studio kholein", "https://studio.youtube.com");
  list.append(...video.steps.map(step => make("li", step)));
  studio.className = "chip";
  tools.append(makeButton("Package ka folder kholein", () => videoRequest(`/${video.id}/open?place=upload`)), studio);
  box.replaceChildren(makeSection("Kya karna hai", list, tools), copyBox("Title", video.upload.title), copyBox("Description", video.upload.description),
    copyBox("Tags", video.upload.tags.join(", ")), copyBox("Pinned comment", video.upload.comment), done);
}

// Show "Save" and "Undo" while there are changes.
function showEdited() {
  $("script-save").hidden = !edited;
}

async function saveScript() {
  const video = currentVideo();
  const read = (card, name) => card.querySelector(`[data-field=${name}]`).value;
  const body = { scenes: [...document.querySelectorAll("#script-result .scene")].map(card => ({ say: read(card, "say"), show: read(card, "show") })), upload: null };
  const upload = $("upload-card");
  if (upload) {
    body.upload = { title: read(upload, "title"), description: read(upload, "description"), comment: read(upload, "comment"),
                    tags: read(upload, "tags").split(",").map(tag => tag.trim()).filter(Boolean) };
  }
  if (!await videoRequest(`/${video.id}/script`, "PUT", body)) return;
  undoEdits();
  videoMessage("Save ho gaya.");
}

// Forget changes that were not saved, and show what the server has.
function undoEdits() {
  edited = false;
  drawn = "";
  showEdited();
  loadVideos();
}

// Start something that takes a while, then follow the progress.
async function work(address, body = null) {
  videoMessage("");
  if (await videoRequest(address, "POST", body)) loadVideos();
}

async function startVideo(event) {
  event.preventDefault();
  if (edited) return videoMessage("Pehle Content page par apni tabdeeliyan save karein.");
  videoMessage("");
  const made = await videoRequest("", "POST", { topic: $("video-topic").value.trim(), minutes: +$("video-minutes").value,
                                                language: $("video-language").value });
  if (!made) return;
  $("video-topic").value = "";
  chosen = made.id;
  loadVideos();
}

async function startScript(id, angle = null) {
  if (edited) return videoMessage("Pehle Content page par apni tabdeeliyan save karein.");
  videoMessage("");
  if (!await videoRequest(`/${id}/script`, "POST", { angle })) return;
  showPage("content");
  loadVideos();
}

async function removeVideo(id) {
  if (!await videoRequest(`/${id}`, "DELETE")) return;
  edited = false;
  showEdited();
  loadVideos();
}

async function stopWork() {
  if (await videoRequest("/stop")) videoMessage("Maujooda qadam ke baad ruk jayega.");
}

$("video-form").addEventListener("submit", startVideo);
$("script-save-button").addEventListener("click", saveScript);
$("script-undo").addEventListener("click", undoEdits);
document.querySelectorAll(".job button").forEach(button => button.addEventListener("click", stopWork));
addEventListener("beforeunload", event => edited && event.preventDefault());
loadVideos();
