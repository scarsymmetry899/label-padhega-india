/* Label Padhega India — camera, on-device scans, compare sheet, type-ahead. */
(function () {
  const STRINGS = {
    hi: {
      prototype: "प्रोटोटाइप · यह लाइव साइट नहीं है",
      discover: "खोजें",
      scan: "स्कैन",
      compare: "तुलना",
      myscans: "मेरे स्कैन",
      more: "और",
      scanlabel: "लेबल स्कैन करें",
      openscamera: "कैमरा खुलता है",
      upload: "फोटो अपलोड",
      barcode: "बारकोड स्कैन",
      tip: "सुझाव: पैक का आगे और पीछे, दोनों जोड़ें।",
      recent: "हाल के स्कैन",
      recentempty: "सेव किए स्कैन इसी फोन पर रहते हैं।",
      typeinstead: "सामग्री टाइप करें",
      reading: "लेबल पढ़ रहे हैं...",
      frontback: "आगे और पीछे · अतिरिक्त टैप नहीं",
      ingredients: "सामग्री",
      contribute: "योगदान और स्रोत",
      comparetitle: "तुलना",
    },
  };

  const $ = (id) => document.getElementById(id);
  let photos = [];
  let dbPromise = null;

  function applyLang(lang) {
    const pack = STRINGS[lang];
    document.documentElement.lang = lang === "hi" ? "hi" : "en";
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.getAttribute("data-i18n");
      const english = node.getAttribute("data-en") || node.textContent;
      if (!node.getAttribute("data-en")) node.setAttribute("data-en", english);
      node.textContent = pack && pack[key] ? pack[key] : node.getAttribute("data-en");
    });
    document.querySelectorAll("[data-lang]").forEach((button) => {
      const on = button.getAttribute("data-lang") === lang;
      button.classList.toggle("on", on);
      button.classList.toggle("off", !on);
    });
    localStorage.setItem("lpi.lang", lang);
  }

  function openDb() {
    if (!dbPromise) {
      dbPromise = new Promise((resolve, reject) => {
        const request = indexedDB.open("lpi-scans", 1);
        request.onupgradeneeded = () => {
          const db = request.result;
          if (!db.objectStoreNames.contains("scans")) db.createObjectStore("scans", { keyPath: "id" });
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
    }
    return dbPromise;
  }

  async function idbPut(record) {
    const db = await openDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction("scans", "readwrite");
      tx.objectStore("scans").put(record);
      tx.oncomplete = resolve;
      tx.onerror = () => reject(tx.error);
    });
  }

  async function idbAll() {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction("scans", "readonly");
      const request = tx.objectStore("scans").getAll();
      request.onsuccess = () => resolve(request.result || []);
      request.onerror = () => reject(request.error);
    });
  }

  function indexScans() {
    try {
      return JSON.parse(localStorage.getItem("lpi.scanIndex") || "[]");
    } catch (_err) {
      return [];
    }
  }

  function remember(scan) {
    const row = {
      id: scan.barcode || String(Date.now()),
      product_name: scan.product_name,
      brands: (scan.brands || []).join(", "),
      grade: scan.grade,
      score: scan.score,
      when: "Just now",
      column: scan.column,
    };
    const next = [row, ...indexScans().filter((item) => item.id !== row.id)].slice(0, 12);
    localStorage.setItem("lpi.scanIndex", JSON.stringify(next));
    return row;
  }

  function paintRecent() {
    const host = $("recent-row");
    if (!host) return;
    const rows = indexScans().slice(0, 3);
    if (!rows.length) return;
    host.innerHTML = "";
    rows.forEach((row) => {
      const card = document.createElement("a");
      const grade = row.grade || "U";
      card.className = "scan-card";
      card.href = "/my-scans";
      card.innerHTML =
        `<div class="name">${escapeHtml(row.product_name)}</div>` +
        `<div class="brand">${escapeHtml(row.brands || "")}${row.when ? " · " + escapeHtml(row.when) : ""}</div>` +
        `<span class="grade-badge grade-${escapeHtml(grade)}">${escapeHtml(grade)} · ${row.score}</span>`;
      host.appendChild(card);
    });
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  async function downscale(file) {
    const bitmap = await createImageBitmap(file);
    let edge = 1600;
    let quality = 0.72;
    let blob = await paint(bitmap, edge, quality);
    while (blob.size > 1200000 && (quality > 0.45 || edge > 1000)) {
      if (quality > 0.45) quality -= 0.08;
      else edge -= 200;
      blob = await paint(bitmap, edge, quality);
    }
    bitmap.close?.();
    return new File([blob], "label.jpg", { type: "image/jpeg" });
  }

  function paint(bitmap, edge, quality) {
    const scale = Math.min(1, edge / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob((blob) => resolve(blob), "image/jpeg", quality));
  }

  function showReading() {
    const screen = $("reading");
    if (!screen) return;
    screen.hidden = false;
    $("photo-count").textContent = String(photos.length);
    const frontState = $("slot-front-state");
    const backState = $("slot-back-state");
    frontState.className = photos[0] ? "ok" : "s";
    frontState.textContent = photos[0] ? "● Saved" : "Waiting";
    backState.className = photos[1] ? "ok" : "s";
    backState.textContent = photos[1] ? "● Saved" : photos[0] ? "Reading now" : "Add the back";
    $("slot-front").classList.toggle("active", Boolean(photos[0]) && photos.length < 2);
    $("slot-back").classList.toggle("active", photos.length > 1);
    setArt("art-front", photos[0]);
    setArt("art-back", photos[1]);
    const shot = $("finder-shot");
    if (shot && photos.length) {
      shot.innerHTML = `<img alt="" src="${fileUrl(photos[photos.length - 1])}" />`;
    }
  }

  function fileUrl(file) {
    return URL.createObjectURL(file);
  }

  function setArt(id, file) {
    const node = $(id);
    if (!node || !file) return;
    node.innerHTML = `<img alt="" src="${fileUrl(file)}" />`;
  }

  let scanBusy = false;
  let scanAgain = false;
  async function runScan() {
    if (scanBusy) {
      scanAgain = true;
      return;
    }
    scanBusy = true;
    showReading();
    try {
      const body = new FormData();
      photos.slice(0, 2).forEach((file) => body.append("photos", file, file.name));
      const response = await fetch("/api/scan", { method: "POST", body });
      const payload = await response.json();
      $("reading").hidden = true;
      revealVerdict(payload.html || "", payload.scan);
    } catch (_err) {
      $("reading").hidden = true;
      revealVerdict(
        '<article class="grade-hero" id="verdict-card"><div class="prod-kicker">Couldn\'t read this label</div><h1 class="prod-name">Try again</h1><p class="hint">The photo didn\'t come through. Include the front and the back, in good light.</p><div class="row-btns" style="margin-top:10px;"><button type="button" class="btn btn-accent" id="scan-again">Scan again</button></div></article>',
        null,
      );
    } finally {
      scanBusy = false;
      if (scanAgain) {
        scanAgain = false;
        runScan();
      }
    }
  }

  let fileQueue = Promise.resolve();

  function revealVerdict(html, scan) {
    document.querySelector(".scan-home")?.classList.add("is-again");
    const host = $("live-verdict");
    if (!host) return;
    host.innerHTML = html;
    if (scan) {
      paintMiniThumbs(host);
      window.__lpiLastScan = scan;
    }
    bindVerdict(host);
    window.scrollTo(0, 0);
    host.querySelector("#verdict-card")?.scrollIntoView({ block: "start" });
  }

  function takeFiles(list) {
    const incoming = [...list].slice(0, 2);
    fileQueue = fileQueue.then(async () => {
      for (const file of incoming) {
        if (photos.length >= 2) photos.shift();
        photos.push(await downscale(file));
      }
      showReading();
      await runScan();
    });
    return fileQueue;
  }

  async function openCamera() {
    const input = $("cam-file");
    if (!navigator.mediaDevices?.getUserMedia) {
      input.click();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      showReading();
      let video = $("live-video");
      if (!video) {
        video = document.createElement("video");
        video.id = "live-video";
        video.className = "live-video";
        video.setAttribute("playsinline", "");
        video.autoplay = true;
        $("reading-preview").prepend(video);
      }
      video.srcObject = stream;
      video.onclick = async () => {
        const canvas = document.createElement("canvas");
        canvas.width = video.videoWidth || 1280;
        canvas.height = video.videoHeight || 720;
        canvas.getContext("2d").drawImage(video, 0, 0);
        const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
        stream.getTracks().forEach((track) => track.stop());
        video.remove();
        await takeFiles([new File([blob], "camera.jpg", { type: "image/jpeg" })]);
      };
    } catch (_err) {
      input.click();
    }
  }

  async function scanBarcode() {
    const Detector = window.BarcodeDetector;
    if (!Detector || !navigator.mediaDevices?.getUserMedia) {
      $("cam-file").click();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      showReading();
      const video = document.createElement("video");
      video.className = "live-video";
      video.setAttribute("playsinline", "");
      video.autoplay = true;
      video.srcObject = stream;
      $("reading-preview").prepend(video);
      const detector = new Detector({ formats: ["ean_13", "ean_8", "upc_a", "upc_e", "code_128"] });
      const timer = setInterval(async () => {
        if (video.readyState < 2) return;
        const codes = await detector.detect(video);
        if (!codes.length) return;
        clearInterval(timer);
        stream.getTracks().forEach((track) => track.stop());
        video.remove();
        $("reading").hidden = true;
        const code = codes[0].rawValue;
        const sug = await fetch("/api/suggest?q=" + encodeURIComponent(code));
        const sugData = await sug.json();
        const exact = (sugData.results || []).find((row) => row.barcode === code);
        if (exact) {
          location.href = "/product/" + encodeURIComponent(code);
          return;
        }
        const looked = await fetch("/api/lookup?q=" + encodeURIComponent(code));
        const lookedData = await looked.json();
        const hit = (lookedData.results || [])[0];
        if (hit && hit.column) {
          pushExtra(hit.column);
          location.href = "/compare";
          return;
        }
        location.href = "/discover?q=" + encodeURIComponent(code);
      }, 400);
    } catch (_err) {
      $("cam-file").click();
    }
  }

  function bindVerdict(root) {
    const scan = window.__lpiLastScan || readPayload(root);
    root.querySelector("#add-compare")?.addEventListener("click", () => {
      if (!scan) return;
      pushExtra(scan.column);
      location.href = "/compare";
    });
    root.querySelector("#save-myscan")?.addEventListener("click", async () => {
      if (!scan) return;
      remember(scan);
      await idbPut({ ...scan, id: scan.barcode || String(Date.now()), savedAt: Date.now(), photos: photos.slice() });
      location.href = "/my-scans";
    });
    root.querySelector("#scan-again")?.addEventListener("click", () => {
      document.querySelector(".scan-home")?.classList.remove("is-again");
      const host = $("live-verdict");
      if (host) host.innerHTML = "";
      photos = [];
      window.scrollTo(0, 0);
    });
    root.querySelector("#save-catalogue")?.addEventListener("click", async () => {
      if (!scan) return;
      const ok = window.confirm("Add this product to the shared catalogue? Everyone can see it. This is separate from My scans on this phone.");
      if (!ok) return;
      const response = await fetch("/api/catalogue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirm: true,
          product_name: scan.product_name,
          brands_text: (scan.brands || []).join(", "),
          ingredients_text: scan.ingredients || "",
          barcode: scan.barcode || "",
        }),
      });
      const payload = await response.json();
      window.alert(payload.message || "Could not save.");
    });
  }

  function readPayload(root) {
    const node = root.querySelector("#scan-payload");
    if (!node) return null;
    try {
      return JSON.parse(node.textContent || "{}");
    } catch (_err) {
      return null;
    }
  }

  function extras() {
    try {
      return JSON.parse(sessionStorage.getItem("lpi.extraColumns") || "[]");
    } catch (_err) {
      return [];
    }
  }

  function pushExtra(column) {
    if (!column) return;
    const next = extras().filter((item) => item.barcode !== column.barcode || item.name !== column.name);
    next.push(column);
    sessionStorage.setItem("lpi.extraColumns", JSON.stringify(next.slice(-4)));
  }

  function wireSuggest(input) {
    const menu = $(input.getAttribute("data-suggest"));
    if (!menu) return;
    let timer = 0;
    let ticket = 0;
    input.addEventListener("input", () => {
      window.clearTimeout(timer);
      const q = input.value.trim();
      const mine = ++ticket;
      timer = window.setTimeout(async () => {
        if (q.length < 1) {
          menu.hidden = true;
          return;
        }
        const response = await fetch("/api/suggest?q=" + encodeURIComponent(q));
        if (mine !== ticket) return;
        const payload = await response.json();
        menu.innerHTML = "";
        (payload.results || []).forEach((row) => {
          const li = document.createElement("li");
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = `${row.product_name} · ${row.grade} ${row.score}`;
          button.addEventListener("click", () => {
            location.href = "/product/" + encodeURIComponent(row.barcode);
          });
          li.appendChild(button);
          menu.appendChild(li);
        });
        menu.hidden = menu.childElementCount === 0;
      }, 180);
    });
  }

  function wireCompare() {
    const sheet = $("add-sheet");
    if (!sheet) return;
    let tab = "catalogue";
    document.querySelectorAll("[data-add]").forEach((button) => {
      button.addEventListener("click", () => {
        tab = button.getAttribute("data-add") === "online" ? "online" : button.getAttribute("data-add");
        sheet.hidden = false;
        const dim = $("add-dim");
        if (dim) dim.hidden = false;
        document.querySelectorAll("#add-sheet .tab").forEach((node) => {
          node.classList.toggle("on", node.getAttribute("data-tab") === tab);
        });
        fillAdd("");
      });
    });
    document.querySelectorAll("#add-sheet .tab").forEach((node) => {
      node.addEventListener("click", () => {
        tab = node.getAttribute("data-tab");
        document.querySelectorAll("#add-sheet .tab").forEach((other) => other.classList.toggle("on", other === node));
        fillAdd($("add-q").value.trim());
      });
    });
    $("add-dim")?.addEventListener("click", () => {
      sheet.hidden = true;
      $("add-dim").hidden = true;
    });
    let timer = 0;
    let ticket = 0;
    $("add-q")?.addEventListener("input", () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => fillAdd($("add-q").value.trim()), 200);
    });

    async function fillAdd(query) {
      const mine = ++ticket;
      const host = $("add-results");
      host.innerHTML = "";
      if (tab === "scans") {
        indexScans().filter((row) => !query || row.product_name.toLowerCase().includes(query.toLowerCase())).forEach((row) => {
          host.appendChild(resultCard(row.product_name, row.brands, `${row.grade} · ${row.score}`, "", () => {
            pushExtra(row.column);
            location.href = "/compare";
          }));
        });
        return;
      }
      if (tab === "online") {
        if (query.length < 2) return;
        const response = await fetch("/api/lookup?q=" + encodeURIComponent(query));
        const payload = await response.json();
        if (mine !== ticket) return;
        if (payload.error) {
          host.textContent = payload.error;
          return;
        }
        (payload.results || []).forEach((hit) => host.appendChild(lookupCard(hit)));
        const note = document.createElement("p");
        note.className = "hint";
        note.textContent = "Open Food Facts (ODbL). Unverified until you confirm a hit.";
        host.appendChild(note);
        return;
      }
      if (query.length < 1) return;
      const response = await fetch("/api/suggest?q=" + encodeURIComponent(query));
      const payload = await response.json();
      if (mine !== ticket) return;
      (payload.results || []).forEach((row) => {
        host.appendChild(resultCard(row.product_name, row.brands, `${row.grade} · ${row.score}`, "Catalogue", () => addBarcode(row.barcode)));
      });
    }
  }

  function addBarcode(barcode) {
    const params = new URLSearchParams(location.search);
    const have = [params.get("left"), params.get("right"), ...(params.get("also") || "").split(",")].filter(Boolean);
    if (have.includes(barcode) || have.length >= 4) {
      location.href = "/compare?" + params.toString();
      return;
    }
    if (!params.get("left")) params.set("left", barcode);
    else if (!params.get("right")) params.set("right", barcode);
    else params.set("also", [...(params.get("also") || "").split(",").filter(Boolean), barcode].join(","));
    location.href = "/compare?" + params.toString();
  }

  function resultCard(title, meta, badge, source, onAdd) {
    const card = document.createElement("article");
    const letter = String(badge || "U").trim().charAt(0).toUpperCase() || "U";
    card.className = "result-row";
    card.innerHTML =
      `<div class="hit-top"><div><div class="hit-name">${escapeHtml(title)}</div>` +
      `<div class="hint">${escapeHtml(meta || "")}${source ? " · " + escapeHtml(source) : ""}</div></div>` +
      `<span class="grade-badge grade-${escapeHtml(letter)}">${escapeHtml(badge || "")}</span></div>`;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-accent";
    button.textContent = "Add to compare";
    button.addEventListener("click", onAdd);
    card.appendChild(button);
    return card;
  }

  function lookupCard(hit) {
    const card = document.createElement("article");
    const missing = Boolean(hit.ingredients_missing);
    card.className = missing && !hit.scored ? "result-row ghost" : "result-row";
    const grade = hit.scored ? `Provisional ${hit.grade} · ${hit.score}` : "";
    const stamp = hit.source === "gemini" ? "Unverified · Gemini" : "Unverified · Open Food Facts";
    const chips = [];
    if (hit.palm) chips.push('<span class="chip chip-fail">Palm oil</span>');
    if (hit.sugar_line) chips.push(`<span class="chip chip-fail">${escapeHtml(hit.sugar_line)}</span>`);
    if (hit.kid_label) {
      const kidClass = /avoid/i.test(hit.kid_label) ? "chip-fail" : "chip-warn";
      chips.push(`<span class="chip ${kidClass}">${escapeHtml(hit.kid_label)}</span>`);
    }
    card.innerHTML =
      `<div class="hit-top"><div>` +
      `<div class="hit-name">${escapeHtml(hit.product_name)}</div>` +
      `<div class="hint">${escapeHtml(hit.brands || "")}${hit.barcode ? " · barcode " + escapeHtml(hit.barcode) : ""}</div>` +
      `</div><span class="unverified">${missing && !hit.scored ? "Ingredients missing" : stamp}</span></div>` +
      (hit.scored
        ? `<div class="chip-row"><span class="grade-badge grade-${escapeHtml(hit.grade || "U")}">${escapeHtml(grade)}</span>${chips.join("")}</div>`
        : "") +
      `<p class="hit-summary">${escapeHtml(hit.summary || hit.nutrition_line || "")}</p>`;
    if (hit.scored && hit.column) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-accent";
      button.textContent = "Add to compare";
      button.addEventListener("click", () => {
        pushExtra(hit.column);
        location.href = "/compare" + location.search;
      });
      card.appendChild(button);
    }
    return card;
  }

  async function mergeExtras() {
    const extra = extras();
    const root = $("compare-root");
    if (!root || !extra.length) return;
    const params = new URLSearchParams(location.search);
    const barcodes = [params.get("left"), params.get("right"), ...(params.get("also") || "").split(",")].filter(Boolean);
    const response = await fetch("/api/compare-board", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ barcodes, columns: extra }),
    });
    root.innerHTML = await response.text();
    const count = Math.max(0, root.querySelectorAll(".ctable thead th").length - 1);
    const label = $("compare-count");
    if (label && count) label.textContent = `${count} of 4 products`;
  }

  function paintMyScans() {
    const host = $("myscan-list");
    if (!host) return;
    const rows = indexScans();
    $("myscan-empty").hidden = rows.length > 0;
    rows.forEach((row) => {
      const line = document.createElement("article");
      const grade = row.grade || "U";
      line.className = "list-item";
      line.innerHTML =
        `<span class="grade-badge grade-${escapeHtml(grade)}">${escapeHtml(grade)} · ${row.score}</span>` +
        `<div><h3>${escapeHtml(row.product_name)}</h3><div class="meta">${escapeHtml(row.brands || "")}${row.when ? " · " + escapeHtml(row.when) : ""}</div></div>`;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "plus";
      button.textContent = "+ Compare";
      button.addEventListener("click", () => {
        pushExtra(row.column);
        location.href = "/compare";
      });
      line.appendChild(button);
      host.appendChild(line);
    });
  }

  document.addEventListener("click", (event) => {
    const link = event.target.closest?.(".flag-link");
    if (!link) return;
    event.preventDefault();
    const dialog = $("edu-pop");
    $("edu-pop-title").textContent = link.getAttribute("data-title") || "";
    $("edu-pop-body").textContent = link.getAttribute("data-blurb") || "";
    $("edu-pop-link").href = link.getAttribute("href") || "/additives";
    dialog.showModal?.();
  });
  $("edu-pop-close")?.addEventListener("click", () => $("edu-pop").close());

  function openMore() {
    $("more-sheet").hidden = false;
    if ($("more-dim")) $("more-dim").hidden = false;
  }
  function closeMore() {
    $("more-sheet").hidden = true;
    if ($("more-dim")) $("more-dim").hidden = true;
  }
  $("more-open")?.addEventListener("click", openMore);
  $("more-open-desk")?.addEventListener("click", openMore);
  $("more-dim")?.addEventListener("click", closeMore);

  function paintMiniThumbs(root) {
    const front = root.querySelector("#mini-front");
    const back = root.querySelector("#mini-back");
    if (photos[0] && front) front.insertAdjacentHTML("afterbegin", `<img alt="Front" src="${fileUrl(photos[0])}" />`);
    if (photos[1] && back) back.insertAdjacentHTML("afterbegin", `<img alt="Back" src="${fileUrl(photos[1])}" />`);
  }
  $("theme-toggle")?.addEventListener("click", () => document.documentElement.classList.toggle("dark"));

  document.querySelectorAll("[data-lang]").forEach((button) => {
    button.addEventListener("click", () => applyLang(button.getAttribute("data-lang")));
  });
  applyLang(localStorage.getItem("lpi.lang") || "en");

  $("open-camera")?.addEventListener("click", openCamera);
  $("upload-photo")?.addEventListener("click", () => $("upload-file").click());
  $("scan-barcode")?.addEventListener("click", scanBarcode);
  $("cam-file")?.addEventListener("change", () => takeFiles($("cam-file").files));
  $("upload-file")?.addEventListener("change", () => takeFiles($("upload-file").files));
  document.querySelectorAll(".suggest-input").forEach(wireSuggest);
  if ($("scan-payload")) {
    window.__lpiLastScan = readPayload(document);
    bindVerdict(document);
  }
  if (document.querySelector("#verdict-card")) window.scrollTo(0, 0);
  paintRecent();
  paintMyScans();
  wireCompare();
  mergeExtras();
})();
