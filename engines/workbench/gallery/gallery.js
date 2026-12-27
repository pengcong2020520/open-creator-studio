(() => {
  "use strict";
  const $ = selector => document.querySelector(selector);
  const {kind, workspace, labels, items, updated, format} = JSON.parse($("#section").textContent);
  const viewer = $("#viewer"), leave = $("#leave"), manual = $("#manual"), tray = $("#tray");
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const button = (text, handler, cls) => {
    const b = node("button", text, cls);
    b.addEventListener("click", handler);
    return b;
  };
  const combine = parts => parts.filter(Boolean).join(" · ");
  const notice = (el, value) => {
    el.textContent = value;
    el.hidden = !value;
  };
  const marked = (el, yes) => el.setAttribute("aria-pressed", String(yes));

  // Only opaque handles are kept in this tab. Distinguish separately unpacked copies too.
  let folder = 0;
  for (const ch of new URL(".", location.href).pathname) folder = Math.imul(31, folder) + ch.charCodeAt(0);
  const prefix = workspace + ":" + folder + ":";
  const chosen = new Set();
  let portable = true, leaving = false, destination;
  const selected = () => items.filter(c => c.token && chosen.has(c.token));
  function remember() {
    if (!portable) return;
    try {
      const rows = selected();
      for (const key of kind ? [kind] : Object.keys(labels)) {
        const tokens = rows.filter(c => c.kind === key).map(c => c.token);
        if (tokens.length) sessionStorage.setItem(prefix + key, JSON.stringify(tokens));
        else sessionStorage.removeItem(prefix + key);
      }
    } catch {
      portable = false;
    }
  }
  function restore() {
    if (!portable) return;
    const found = new Set();
    const valid = new Set(items.map(c => c.token));
    let stale = false;
    try {
      sessionStorage.setItem(prefix, "1");
      sessionStorage.removeItem(prefix);
      for (const key of Object.keys(labels)) {
        const tokens = JSON.parse(sessionStorage.getItem(prefix + key) || "[]");
        if (Array.isArray(tokens)) for (const t of tokens) {
          if (typeof t !== "string" || !/^[0-9a-f]{64}$/.test(t)) continue;
          if ((!kind || key === kind) && !valid.has(t)) stale = true;
          else found.add(t);
        }
      }
    } catch {
      portable = false;
      return;
    }
    chosen.clear();
    for (const t of found) chosen.add(t);
    if (stale) {
      notice($(kind ? "#notice" : "#change"), "部分条目已失效或换版，已从本次备选移除。");
      remember();
    }
  }
  function reflect(el, c) {
    const checked = chosen.has(c.token);
    el.hidden = !c.selectable;
    el.textContent = checked ? "移出备选" : "加入备选";
    el.setAttribute("aria-label", el.textContent + "，" + c.title);
    marked(el, checked);
  }
  function update() {
    if (kind) {
      $("#chosen").textContent = "备选" + (chosen.size ? " " + chosen.size : "清单");
      for (const el of document.querySelectorAll(".pick")) reflect(el, el.card);
      if (viewer.open) reflect($("#pick"), current);
    }
    if (!portable) notice($("#notice"), "浏览器无法跨页暂存，请在离开前保存本页备选。");
    if (!kind || leave.open) showChoices();
  }
  function toggle(c) {
    if (!c.token) return;
    if (chosen.has(c.token)) chosen.delete(c.token);
    else chosen.add(c.token);
    remember();
    update();
  }

  function selectText(el) {
    el.focus();
    const range = document.createRange();
    range.selectNodeContents(el);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }
  async function copy(text, host) {
    const feedback = host.querySelector(".feedback");
    notice(feedback, "");
    let copied = false;
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch {
      // Some file browsers only offer the older user-gesture copy action.
      const scratch = node("span", text, "sr");
      host.append(scratch);
      try {
        selectText(scratch);
        copied = Boolean(window.getSelection().toString()) && document.execCommand("copy") === true;
      } catch { /* Give the reader the real text below. */ }
      scratch.remove();
    }
    if (copied) {
      notice(feedback, "已复制，可直接发给助手。");
    } else {
      manual.querySelector("p").textContent = text;
      manual.showModal();
      selectText(manual.querySelector("p"));
    }
  }

  function showChoices() {
    const rows = selected();
    $("#count").textContent = rows.length + " 条";
    $("#choices").replaceChildren();
    notice(tray.querySelector(".feedback"), "");
    for (const c of rows) {
      const entry = node("article"), info = node("div");
      info.append(node("small", combine([labels[c.kind], c.edition, c.span, c.saved && "已收藏"])),
                  node("h2", c.title));
      const remove = button("移除", () => {
        const i = [...$("#choices").children].indexOf(entry);
        toggle(c);
        const buttons = $("#choices").querySelectorAll(".remove");
        (buttons[i] || buttons[i - 1] || $("#stay") || $("#back")).focus();
      }, "remove");
      remove.setAttribute("aria-label", "移除，" + c.title);
      const one = button("复制给助手", () => copy(c.message, tray));
      one.setAttribute("aria-label", "复制给助手，" + c.title);
      entry.append(info, one, remove);
      $("#choices").append(entry);
    }
    if (!rows.length) $("#choices").append(node("p", "还没有备选。去分库点“加入备选”，就能在这里一起查看。", "empty"));
    tray.querySelector(".actions").hidden = !rows.length;
  }
  $("#copy-all").onclick = () => copy(selected().map(c => c.message).join("\n"), tray);
  $("#export").onclick = () => {
    const entries = selected().map(({kind, id, revision, token}) => ({kind, id, revision, token}));
    const blob = new Blob([JSON.stringify({format, items: entries})], {type: "application/json"});
    const link = node("a");
    link.href = URL.createObjectURL(blob);
    link.download = "工作台备选清单.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    notice(tray.querySelector(".feedback"), "请检查下载，将清单交给本地助手导入。核对版本和许可后，在分库看“已收藏”。");
  };
  function guard(url) {
    if (portable || !chosen.size) return false;
    destination = url;
    stop();
    $("#discard").hidden = !url;
    $("#stay").textContent = url ? "留下" : "关闭";
    $("#scope").textContent = "本页备选无法跨页保留。请先复制或保存清单，再决定是否离开。";
    leave.showModal();
    showChoices();
    return true;
  }
  $("#switch").onchange = event => {
    const url = event.target.value;
    event.target.value = kind ? $("nav [aria-current]").getAttribute("href") : "";
    if (url && !guard(url)) location.assign(url);
  };
  for (const a of document.querySelectorAll(".bar a")) a.addEventListener("click", event => {
    if (kind && a.id === "chosen" && !portable) {
      event.preventDefault();
      if (!guard(null)) notice($("#notice"), "还没有本页备选，请先点“加入备选”。");
    } else if (guard(a.href)) event.preventDefault();
  });
  for (const d of document.querySelectorAll("dialog")) d.addEventListener("click", event => {
    if (event.target !== d) return;
    const rect = d.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right ||
        event.clientY < rect.top || event.clientY > rect.bottom) d.close();
  });
  manual.querySelector("button").onclick = () => manual.close();
  manual.onclose = () => { manual.querySelector("p").textContent = ""; };
  window.addEventListener("pageshow", event => {
    if (!event.persisted) return;
    restore();
    update();
  });
  restore();
  update();
  if (!kind) {
    if (location.hash === "#" + encodeURIComponent("继续浏览") && history.length > 1) {
      $("#back").onclick = event => { event.preventDefault(); history.back(); };
    }
    return;
  }
  $("#chosen").hash = "继续浏览";
  $("#stay").onclick = () => leave.close();
  $("#discard").onclick = () => {
    leaving = true;
    location.assign(destination);
  };
  window.addEventListener("beforeunload", event => {
    if (!portable && chosen.size && !leaving) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  const list = $("#list"), large = $("#large");
  const sound = kind === "music" || kind === "sfx";
  const ready = c => Boolean(c.preview?.thumb || c.preview?.audio);
  const length = clip => (clip.range_ms[1] - clip.range_ms[0]) / 1000;
  const duration = clip => clip?.range_ms && length(clip) + " 秒";
  const pendingSeeks = new WeakMap();
  let active, current, opener, filtered, page = 0;
  function stop() {
    if (!active) return;
    const medium = active;
    active = null;
    pendingSeeks.delete(medium);
    medium.pause();
    medium.currentTime = 0;
    if (medium.tagName === "VIDEO") medium.muted = true;
    medium.closest(".art")?.classList.remove("playing");
  }
  async function play(medium, warning) {
    if (medium !== active) stop();
    active = medium;
    try {
      await medium.play();
      if (active === medium) medium.closest(".art")?.classList.add("playing");
    } catch {
      if (medium === active) {
        stop();
        warning.textContent = "无法播放，请刷新预览";
      }
    }
  }
  const visibility = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting) {
        const img = target.querySelector("img[data-src]");
        if (img) {
          img.src = img.dataset.src;
          img.removeAttribute("data-src");
        }
      } else if (active && target.contains(active)) stop();
    }
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  window.addEventListener("pagehide", stop);
  window.addEventListener("blur", () => { if (active && !active.muted) stop(); });

  function playback(player, clip, audio) {
    const row = node("div", null, "playbar"), warning = node("small");
    const slider = node("input"), clock = node("span", "", "clock");
    slider.type = "range";
    slider.min = slider.value = "0";
    slider.max = String(length(clip));
    slider.step = "0.01";
    slider.setAttribute("aria-label", audio ? "试听进度" : "预览进度");
    // WebKit can accept currentTime during loadedmetadata and silently return
    // to zero as the first frame arrives. Wait for decodable data and coalesce
    // drags while seeking. Only a paused reset to zero warrants one retry.
    function seek(event) {
      if (!player.isConnected) {
        pendingSeeks.delete(player);
        return;
      }
      const request = pendingSeeks.get(player);
      if (!request || player.readyState < 2 || player.seeking) return;
      const missed = player.paused && player.currentTime === 0 && request.target > 0;
      if (request.attempts === 0 || (missed && request.attempts === 1)) {
        request.attempts++;
        player.currentTime = request.target;
        return;
      }
      if (event?.type !== "seeked" && player.currentTime !== request.target) return;
      pendingSeeks.delete(player);
      time(player.currentTime);
    }
    for (const evt of ["loadeddata", "canplay", "progress", "seeked"]) player.addEventListener(evt, seek);
    slider.oninput = () => {
      if (active && active !== player) stop();
      const target = Number(slider.value);
      pendingSeeks.set(player, {target, attempts: 0});
      time(target);
      player.preload = "auto";
      if (!player.src) player.src = audio ? clip.audio : clip.video;
      seek();
    };
    function time(value) {
      // Encoded padding may outlast the time range of this particular version.
      const end = length(clip), position = Math.max(0, Math.min(value, end));
      const rounded = position.toFixed(2);
      const label = Number(rounded) > end ? String(end) : rounded;
      slider.value = String(position);
      slider.setAttribute("aria-valuetext", label + " 秒，共 " + duration(clip));
      clock.textContent = label + " / " + end + " 秒";
    }
    const togglePlay = () => {
      if (!player.paused) return player.pause();
      if (!player.src) player.src = audio ? clip.audio : clip.video;
      play(player, warning);
    };
    const control = button("", togglePlay, "play");
    const unmute = button("", () => {
      player.muted = !player.muted;
      if (!player.muted && player.paused) togglePlay();
    }, "sound");
    function reflectPlayer() {
      control.textContent = player.paused ? (audio ? "试听" : "播放") : "暂停";
      unmute.textContent = player.muted ? "开声试听" : "静音";
      marked(unmute, !player.muted);
    }
    if (!audio) {
      player.poster = clip.thumb;
      player.onclick = togglePlay;
    }
    player.preload = "none";
    for (const evt of ["play", "pause", "volumechange"]) player.addEventListener(evt, reflectPlayer);
    player.ontimeupdate = () => {
      if (!pendingSeeks.has(player) && !player.seeking) time(player.currentTime);
    };
    player.onended = () => {
      if (active !== player) return;
      stop();
      // Reloading the blind poster can discard the final timeupdate.
      time(0);
      // Back to the verified poster even before a seek to frame zero can be painted.
      if (clip.blind) player.load();
    };
    player.onerror = () => {
      pendingSeeks.delete(player);
      warning.textContent = "预览已离线或无法播放，请刷新后重试";
    };
    reflectPlayer();
    time(0);
    row.append(control, slider, clock);
    if (audio) row.append(player);
    if (clip.sound) row.append(unmute);
    row.append(warning);
    return row;
  }
  function video() {
    const v = node("video");
    v.playsInline = v.muted = v.defaultMuted = true;
    v.preload = "none";
    return v;
  }
  function art(c) {
    const box = button("", () => openCard(c, box), "art");
    box.setAttribute("aria-label", "查看，" + c.title);
    if (!c.preview?.thumb) {
      box.append(node("span", c.state, "state"));
      return box;
    }
    const img = node("img"), warning = node("small");
    img.alt = "";
    img.loading = "lazy";
    img.decoding = "async";
    img.dataset.src = c.preview.thumb;
    img.onerror = () => { img.hidden = true; warning.textContent = "缩略图离线"; };
    box.append(img, warning);
    if (kind === "technique" && c.preview.video) {
      const hover = video();
      box.append(hover);
      box.onpointerenter = event => {
        if (event.pointerType !== "mouse" || $("dialog[open]") || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
        if (!hover.src) hover.src = c.preview.video;
        play(hover, warning);
      };
      hover.onended = box.onpointerleave = () => { if (active === hover) stop(); };
    }
    return box;
  }

  function summary(c) {
    if (c.retainedReason) return "保留原画 · " + c.retainedReason;
    if (c.listenHint) return c.listenHint;
    if (c.focus) return c.focus.startsWith("只借鉴") ? c.focus : "只借鉴 · " + c.focus;
    if (!c.selectable && kind === "reference") return c.origin;
    return c.summary;
  }
  function card(c) {
    const article = node("article");
    const pick = button("", () => toggle(c), "pick");
    pick.card = c;
    reflect(pick, c);
    const title = button(c.title, () => openCard(c, title), "title");
    const body = node("div", null, "body");
    const meta = combine([c.category, kind === "history" && !c.snapshot && c.edition,
      !sound && c.preview?.ratio, !sound && duration(c.preview), c.saved && "已收藏"]);
    body.append(title);
    if (summary(c)) body.append(node("p", summary(c)));
    if (sound) {
      article.append(body, c.preview?.audio ? playback(node("audio"), c.preview, true)
        : node("small", c.state), pick);
      article.onclick = event => {
        if (!event.target.closest("button, input")) openCard(c, title);
      };
    } else {
      const foot = node("div", null, "card-foot");
      foot.append(node("small", meta), pick);
      article.append(art(c), body, foot);
    }
    if (sound && meta) body.append(node("small", meta));
    visibility.observe(article);
    return article;
  }

  const size = 12;
  const query = $("#query"), category = $("#category"), state = $("#status"), saved = $("#saved");
  const compact = word => word.normalize("NFKC").toLocaleLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const search = new Map(items.map(c => [c, [
    c.title, c.category, c.intent, c.focus, c.summary, c.origin, c.when, c.mood, c.tempo,
    ...(c.tags || []), ...(c.search || [])
  ].filter(Boolean).map(compact).filter(Boolean)]));
  function matches(c) {
    if (category.value && c.category !== category.value) return false;
    if (state.value && ready(c) !== (state.value === "ready")) return false;
    if (saved.getAttribute("aria-pressed") === "true" && !c.saved) return false;
    return true;
  }
  function results() {
    const candidates = items.filter(matches);
    const needle = compact(query.value);
    if (!needle) return candidates;
    if (kind === "technique") {
      // Match the register's priority. A longer spoken intent wins over its shorter components.
      let best = 0;
      const ranked = [];
      for (const c of candidates) {
        let score = 0;
        for (const term of [c.title, c.category, ...(c.search || [])].filter(Boolean).map(compact)) {
          if (!term) continue;
          if (needle === term) { score = Infinity; break; }
          if (needle.includes(term)) score = Math.max(score, 1 + term.length);
          else if (term.includes(needle)) score = Math.max(score, 1);
        }
        if (score > best) { best = score; ranked.length = 0; }
        if (score && score === best) ranked.push(c);
      }
      if (ranked.length) return ranked;
    }
    const words = query.value.trim().split(/\s+/).map(compact).filter(Boolean);
    return candidates.filter(c => words.every(word => search.get(c).some(s => s.includes(word))));
  }
  function render() {
    stop();
    visibility.disconnect();
    list.replaceChildren();
    filtered = results();
    const pages = Math.ceil(filtered.length / size);
    page = Math.max(0, Math.min(page, pages - 1));
    $("#total").textContent = filtered.length + " 条";
    $("#page").textContent = "第 " + (page + 1) + " 页，共 " + pages + " 页";
    $("#pages").hidden = pages < 2;
    $("#prev").disabled = page === 0;
    $("#next").disabled = page + 1 >= pages;
    if (!filtered.length) {
      const empty = node("div", null, "empty");
      empty.append(node("p", items.length ? "没有找到符合条件的条目" : "这个分库还没有记录"));
      if (items.length) empty.append(button("清除搜索和筛选", () => {
        query.value = category.value = state.value = "";
        marked(saved, false);
        render();
        query.focus();
      }));
      else empty.append(node("small", "在工作台登记内容并刷新分库后，再来这里查看。"));
      list.append(empty);
    }
    list.append(...filtered.slice(page * size, (page + 1) * size).map(card));
  }
  for (const value of new Set(items.map(c => c.category).filter(Boolean))) category.add(new Option(value, value));
  category.hidden = category.length < 3;
  state.hidden = !items.some(ready) || items.every(ready);
  saved.hidden = !items.some(c => c.saved) || items.every(c => c.saved);
  saved.onclick = () => { marked(saved, saved.getAttribute("aria-pressed") !== "true"); page = 0; render(); };
  for (const el of [query, category, state]) el.oninput = () => { page = 0; render(); };
  function turn(step) {
    page += step;
    render();
    list.querySelector("button")?.focus({preventScroll: true});
    $(".filters").scrollIntoView();
  }
  $("#prev").onclick = () => turn(-1);
  $("#next").onclick = () => turn(1);
  $("#updated").textContent = "更新于 " + new Date(updated).toLocaleDateString("zh-CN");

  function stage(c) {
    if (!ready(c)) return node("p", c.state, "state");
    if (sound) return playback(node("audio"), c.preview, true);
    const area = node("div", null, "stage"), frame = node("div", null, "frame");
    if (c.preview.still) {
      const zoom = button("", () => {
        const full = large.querySelector("img");
        full.alt = c.title;
        full.src = c.preview.still;
        large.showModal();
      }, "zoom");
      const picture = node("img");
      picture.src = c.preview.still;
      picture.alt = c.title;
      picture.onerror = () => { zoom.replaceChildren(node("span", "大图已离线，请刷新预览")); zoom.disabled = true; };
      zoom.append(picture, node("span", "放大图片"));
      area.append(zoom);
      return area;
    }
    const versions = node("div", null, "versions"), controls = node("div");
    function show(clip) {
      stop();
      const player = video();
      frame.replaceChildren(player);
      controls.replaceChildren(playback(player, clip, false));
      for (const b of versions.querySelectorAll("button")) marked(b, b.clip === clip);
    }
    if (c.original?.video && !c.retainedReason) {
      for (const [label, clip] of [["原画", c.original], ["效果", c.preview]]) {
        const b = button(label + " " + duration(clip), () => {
          if (b.getAttribute("aria-pressed") !== "true") show(clip);
        });
        b.clip = clip;
        versions.append(b);
      }
      area.append(versions);
    }
    show(c.retainedReason ? c.original : c.preview);
    area.append(frame, controls);
    if (c.mapped) area.append(node("small", "两段时长或时间位置不同，切换后分别从头播放。"));
    if (c.originalState) area.append(node("small", "原画 · " + c.originalState));
    return area;
  }

  function openCard(c, from) {
    stop();
    current = c;
    if (from) opener = from;
    const index = filtered.indexOf(c);
    $("#older").disabled = index === 0;
    $("#newer").disabled = index === filtered.length - 1;
    $("#older").hidden = $("#newer").hidden = filtered.length < 2;
    $("#position").textContent = filtered.length > 1 ? (index + 1) + " / " + filtered.length : labels[kind];
    const title = node("h2", c.title);
    title.id = "name";
    const meta = node("dl");
    for (const [label, value] of [
      ["适用", c.when], ["留意", c.counterexample],
      ["出处", c.origin], ["版本", c.selectable && !c.snapshot && c.edition],
      ["画幅", c.preview?.ratio], ["选段", c.span],
      ["声音", combine([c.mood, c.tempo])], ["范围", c.scope], ["观察", c.observation],
      ["收藏", c.saved && "已收藏"]
    ]) if (value && value !== summary(c)) meta.append(node("dt", label), node("dd", value));
    const detail = $("#detail");
    detail.replaceChildren(stage(c), title);
    if (summary(c)) detail.append(node("p", summary(c), "lead"));
    detail.append(meta);
    if (kind === "technique") {
      const extra = node("details"), examples = node("dl");
      for (const [label, value] of [["时机", c.timing], ["代价", c.cost], ["保留", c.keep], ["变化", c.variation]]) {
        if (value) examples.append(node("dt", label), node("dd", value));
      }
      if (examples.childElementCount) {
        extra.append(node("summary", "更多剪辑取舍"), examples);
        extra.ontoggle = () => {
          if (!extra.open || !extra.isConnected) return;
          const box = extra.getBoundingClientRect(), view = detail.getBoundingClientRect();
          const room = Math.max(0, box.top - view.top);
          detail.scrollTop += Math.min(room, Math.max(0, box.bottom - view.bottom + 12));
        };
        detail.append(extra);
      }
    }
    reflect($("#pick"), c);
    $("#copy").hidden = !c.selectable;
    viewer.querySelector(".actions").hidden = !c.selectable;
    notice(viewer.querySelector(".feedback"), "");
    if (!viewer.open) viewer.showModal();
    detail.scrollTop = 0;
    // Switching to an unavailable item can hide the focused action or replace its player.
    const focus = document.activeElement;
    if (from || !viewer.contains(focus) || focus.disabled || !focus.getClientRects().length) $("#close").focus();
  }
  function browse(step) {
    const next = filtered[filtered.indexOf(current) + step];
    if (next) openCard(next);
  }
  $("#older").onclick = () => browse(-1);
  $("#newer").onclick = () => browse(1);
  $("#close").onclick = () => viewer.close();
  large.querySelector("button").onclick = () => large.close();
  large.querySelector("img").onclick = () => large.close();
  viewer.onkeydown = event => {
    if (event.target.matches("input, textarea, select") || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      browse(event.key === "ArrowLeft" ? -1 : 1);
    }
  };
  viewer.onclose = () => {
    if (viewer.open) return;
    stop();
    $("#detail").replaceChildren();
    opener.focus({preventScroll: true});
  };
  $("#copy").onclick = () => copy(current.message, viewer);
  $("#pick").onclick = () => toggle(current);
  render();
})();
