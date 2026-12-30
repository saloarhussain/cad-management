(function () {
  let trickleTimer = null;
  let hideTimer = null;
  let currentWidth = window.__cadonceBarInitialW || 0;
  let activeNavAbort = null;
  const inflightGets = new Map();
  const pageIntervals = [];
  const nativeSetInterval = window.setInterval.bind(window);

  function clearPageIntervals() {
    while (pageIntervals.length) {
      clearInterval(pageIntervals.pop());
    }
  }

  function getBar() {
    return document.getElementById("cadonce-progress-bar");
  }

  function saveProgress(w) {
    try {
      sessionStorage.setItem("cadonce_nav_progress", JSON.stringify({ w, t: Date.now() }));
    } catch (e) {}
  }

  function clearSavedProgress() {
    try {
      sessionStorage.removeItem("cadonce_nav_progress");
    } catch (e) {}
  }

  function runTrickle(maxCap) {
    const bar = getBar();
    if (!bar) return;
    clearInterval(trickleTimer);
    trickleTimer = setInterval(() => {
      if (currentWidth < maxCap) {
        currentWidth += Math.max(1.2, (maxCap - currentWidth) * 0.14);
        const clamped = Math.min(maxCap, currentWidth);
        bar.style.width = clamped.toFixed(1) + "%";
        saveProgress(clamped);
      }
    }, 120);
  }

  window.startCadonceProgress = function () {
    const bar = getBar();
    if (!bar) return;
    clearInterval(trickleTimer);
    clearTimeout(hideTimer);
    currentWidth = Math.max(currentWidth, 22);
    bar.style.opacity = "1";
    bar.style.width = currentWidth + "%";
    saveProgress(currentWidth);
    runTrickle(90);
  };

  window.finishCadonceProgress = function () {
    const bar = getBar();
    if (!bar) return;
    clearInterval(trickleTimer);
    clearTimeout(hideTimer);
    clearSavedProgress();
    if (bar.style.opacity === "1" || currentWidth > 0) {
      currentWidth = 100;
      bar.style.opacity = "1";
      bar.style.width = "100%";
      hideTimer = setTimeout(() => {
        bar.style.opacity = "0";
        setTimeout(() => {
          currentWidth = 0;
          bar.style.width = "0%";
        }, 220);
      }, 180);
    }
  };

  function resolveNavKey(pathname) {
    if (!pathname || pathname === "/" || pathname === "/designer") return "home";
    if (pathname.startsWith("/projects") || pathname.startsWith("/orders")) return "projects";
    if (pathname.startsWith("/explore") || pathname.startsWith("/products")) return "explore";
    if (pathname.startsWith("/team")) return "team";
    if (pathname.startsWith("/clients")) return "clients";
    if (pathname.startsWith("/inbox") || pathname.startsWith("/ai/whatsapp")) return "inbox";
    if (pathname.startsWith("/transfer")) return "transfer";
    if (pathname.startsWith("/gst-table-13")) return "gst-table-13";
    if (pathname.startsWith("/settings") || pathname.startsWith("/support") || pathname.startsWith("/designer/profile")) return "settings";
    if (pathname.startsWith("/render")) return "render";
    if (pathname.startsWith("/portfolio")) return "portfolio";
    return "";
  }

  const BREADCRUMB_TRAIL_KEY = "cadonce_breadcrumb_trail";
  const BREADCRUMB_LABELS = {
    designer: "Workstation",
    profile: "Profile",
    projects: "Projects",
    orders: "Orders",
    incoming: "Incoming",
    new: "New",
    edit: "Edit",
    request: "Request",
    "sample-brief": "Sample Brief",
    viewport: "Viewport",
    explore: "Explore",
    team: "Team",
    clients: "Clients",
    inbox: "Inbox",
    compose: "Compose",
    transfer: "Transfers",
    "gst-table-13": "GST Table 13",
    settings: "Settings",
    render: "Render",
    portfolio: "Portfolio",
    pricing: "Pricing",
    support: "Support",
    admin: "Admin",
    analytics: "Analytics",
    homepage: "Homepage",
    brief: "Brief",
    products: "Products",
  };

  function formatBreadcrumbSegment(segment) {
    const known = BREADCRUMB_LABELS[String(segment || "").toLowerCase()];
    if (known) return { label: known, title: "" };
    let decoded = segment;
    try {
      decoded = decodeURIComponent(segment);
    } catch (e) {}
    const looksLikeId =
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(decoded) ||
      (/^[a-z0-9_-]{14,}$/i.test(decoded) && /\d/.test(decoded));
    if (looksLikeId) {
      return { label: "#" + decoded.slice(0, 8), title: decoded };
    }
    return {
      label: decoded.replace(/[-_]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
      title: "",
    };
  }

  function isSegmentPrefix(prefix, full) {
    if (prefix.length > full.length) return false;
    for (let i = 0; i < prefix.length; i++) {
      if (prefix[i] !== full[i]) return false;
    }
    return true;
  }

  function renderCadonceBreadcrumbs(pathname) {
    const nav = document.getElementById("cadonce-breadcrumbs");
    const list = document.getElementById("cadonce-breadcrumb-list");
    if (!nav || !list) return;

    const isDesigner = nav.getAttribute("data-is-designer") === "1";
    const rootHref = isDesigner ? "/designer" : "/";
    const rootLabel = isDesigner ? "Workstation" : "Dashboard";
    const currentSegments = String(pathname || "/").split("/").filter(Boolean);

    let savedTrail = [];
    try {
      const raw = sessionStorage.getItem(BREADCRUMB_TRAIL_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      if (Array.isArray(parsed)) savedTrail = parsed.filter((s) => typeof s === "string");
    } catch (e) {}

    let effectiveSegments = currentSegments;
    if (currentSegments.length === 0) {
      effectiveSegments = savedTrail.length > 0 ? savedTrail : [];
    } else if (isSegmentPrefix(currentSegments, savedTrail)) {
      effectiveSegments = savedTrail;
    } else {
      try {
        sessionStorage.setItem(BREADCRUMB_TRAIL_KEY, JSON.stringify(currentSegments));
      } catch (e) {}
    }

    const isAtRoot =
      currentSegments.length === 0 ||
      (isDesigner && currentSegments.length === 1 && currentSegments[0] === "designer");

    list.innerHTML = "";

    const homeLi = document.createElement("li");
    homeLi.className = "flex items-center shrink-0";
    const homeEl = document.createElement(isAtRoot ? "span" : "a");
    if (isAtRoot) {
      homeEl.setAttribute("aria-current", "page");
      homeEl.className = "inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-[#F59E0B]/10 border border-[#F59E0B]/20 text-[#F59E0B] font-semibold";
    } else {
      homeEl.href = rootHref;
      homeEl.className = "inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-neutral-400 hover:text-white hover:bg-white/[0.06] transition-colors";
    }
    const homeIcon = document.createElement("span");
    homeIcon.className = "material-symbols-outlined text-[14px]";
    homeIcon.textContent = "home";
    const homeText = document.createElement("span");
    homeText.textContent = rootLabel;
    homeEl.appendChild(homeIcon);
    homeEl.appendChild(homeText);
    homeLi.appendChild(homeEl);
    list.appendChild(homeLi);

    const startIdx = isDesigner && effectiveSegments[0] === "designer" ? 1 : 0;
    for (let absIdx = startIdx; absIdx < effectiveSegments.length; absIdx++) {
      const seg = effectiveSegments[absIdx];
      const href = "/" + effectiveSegments.slice(0, absIdx + 1).join("/");
      const isCurrent = absIdx === currentSegments.length - 1;
      const isForward = absIdx >= currentSegments.length;
      const info = formatBreadcrumbSegment(seg);

      const li = document.createElement("li");
      li.className = "flex items-center gap-1.5 shrink-0";

      const sep = document.createElement("span");
      sep.className = "text-neutral-600 select-none text-xs leading-none";
      sep.setAttribute("aria-hidden", "true");
      sep.textContent = "/";
      li.appendChild(sep);

      const el = document.createElement(isCurrent ? "span" : "a");
      el.textContent = info.label;
      if (isCurrent) {
        el.setAttribute("aria-current", "page");
        if (info.title) el.title = info.title;
        el.className = "px-2 py-0.5 rounded-md bg-[#F59E0B]/10 border border-[#F59E0B]/20 text-[#F59E0B] font-semibold";
      } else {
        el.href = href;
        el.title = info.title || (isForward ? "Go forward to " + info.label : "Go back to " + info.label);
        el.className = isForward
          ? "px-2 py-0.5 rounded-md text-neutral-500 hover:text-[#F59E0B] hover:bg-white/[0.05] italic transition-colors"
          : "px-2 py-0.5 rounded-md text-neutral-400 hover:text-white hover:bg-white/[0.06] transition-colors";
      }
      li.appendChild(el);
      list.appendChild(li);
    }
  }
  window.renderCadonceBreadcrumbs = renderCadonceBreadcrumbs;

  function applyActiveNavInstant(pathname) {
    renderCadonceBreadcrumbs(pathname);
    const key = resolveNavKey(pathname);
    document.querySelectorAll("#cadonce-bottom-nav .bottom-nav-item").forEach((el) => {
      const match = el.getAttribute("data-nav-key") === key;
      el.classList.toggle("text-[#F59E0B]", match);
      el.classList.toggle("text-neutral-500", !match);
      const icon = el.querySelector(".material-symbols-outlined");
      if (icon) icon.style.fontVariationSettings = match ? "'FILL' 1" : "";
      const lbl = el.querySelector(".bottom-nav-label");
      if (lbl) {
        lbl.classList.toggle("font-extrabold", match);
        lbl.classList.toggle("font-bold", !match);
      }
    });

    document.querySelectorAll("#mobile-nav-drawer .drawer-nav-item").forEach((el) => {
      const match = el.getAttribute("data-nav-key") === key;
      el.classList.toggle("bg-white/5", match);
      el.classList.toggle("text-[#F59E0B]", match);
      el.classList.toggle("text-on-surface-variant", !match);
      const bar = el.querySelector(".drawer-active-bar");
      if (bar) bar.classList.toggle("hidden", !match);
      const dot = el.querySelector(".drawer-active-dot");
      if (dot) dot.classList.toggle("hidden", !match);
      const icon = el.querySelector(".material-symbols-outlined");
      if (icon) icon.style.fontVariationSettings = match ? "'FILL' 1" : "";
      const lbl = el.querySelector(".drawer-nav-label");
      if (lbl) {
        lbl.classList.toggle("opacity-100", match);
        lbl.classList.toggle("opacity-70", !match);
      }
    });

    document.querySelectorAll("#cadonce-sidebar .sidebar-link").forEach((el) => {
      const match = el.getAttribute("data-nav-key") === key;
      el.classList.toggle("bg-white/5", match);
      el.classList.toggle("text-[#F59E0B]", match);
      el.classList.toggle("text-on-surface-variant", !match);
      const bar = el.querySelector(".sidebar-active-bar");
      if (bar) bar.classList.toggle("hidden", !match);
      const dot = el.querySelector(".sidebar-active-dot");
      if (dot) dot.classList.toggle("hidden", !match);
      const icon = el.querySelector(".material-symbols-outlined");
      if (icon) icon.style.fontVariationSettings = match ? "'FILL' 1" : "";
      const lbl = el.querySelector(".sidebar-label");
      if (lbl) {
        lbl.classList.toggle("opacity-100", match);
        lbl.classList.toggle("opacity-70", !match);
      }
    });
  }

  function isTrackableLink(anchor, event) {
    if (!anchor) return false;
    if (event && (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0)) return false;
    if (anchor.hasAttribute("download") || anchor.getAttribute("target") === "_blank") return false;
    const href = anchor.getAttribute("href") || "";
    if (!href || href.startsWith("#") || href.startsWith("javascript:") || href.startsWith("mailto:") || href.startsWith("tel:")) return false;
    try {
      const url = new URL(href, window.location.origin);
      if (url.origin !== window.location.origin) return false;
      if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/auth/")) return false;
      if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return false;
      return true;
    } catch {
      return false;
    }
  }

  function isSpaEligiblePath(pathname) {
    if (!pathname) return false;
    if (pathname === "/render" || pathname.includes("/viewport") || pathname === "/pricing" || pathname === "/home" || pathname === "/admin/homepage") return false;
    if (pathname.startsWith("/auth/") || pathname.startsWith("/api/")) return false;
    return Boolean(document.getElementById("cadonce-main"));
  }

  function warmFetch(url) {
    const existing = inflightGets.get(url);
    if (existing && (Date.now() - existing.ts) < 2000) {
      return existing.promise;
    }
    const promise = fetch(url, {
      credentials: "same-origin",
      headers: { "X-Cadonce-Nav": "1" },
    }).then(async (resp) => {
      const text = await resp.text();
      return { url: resp.url, ok: resp.ok, status: resp.status, text };
    });
    inflightGets.set(url, { ts: Date.now(), promise });
    setTimeout(() => {
      const cur = inflightGets.get(url);
      if (cur && cur.promise === promise) inflightGets.delete(url);
    }, 2500);
    return promise;
  }

  function runInjectedScripts(container) {
    if (!container) return;
    const scripts = Array.from(container.querySelectorAll("script"));
    for (const oldScript of scripts) {
      if (oldScript.type === "importmap" || oldScript.type === "module") continue;
      const newScript = document.createElement("script");
      for (const attr of oldScript.attributes) {
        newScript.setAttribute(attr.name, attr.value);
      }
      if (!oldScript.src && oldScript.textContent) {
        newScript.textContent = oldScript.textContent.replace(/^(const|let)\s+/gm, "var ");
      }
      oldScript.parentNode.replaceChild(newScript, oldScript);
    }
  }

  function applyInstantGroupActive(anchor) {
    const group = anchor?.closest("[data-instant-group]");
    if (!group) return;
    const activeCls = (group.getAttribute("data-active-cls") || "").split(/\s+/).filter(Boolean);
    const inactiveCls = (group.getAttribute("data-inactive-cls") || "").split(/\s+/).filter(Boolean);
    group.querySelectorAll("a[data-instant-pill], a").forEach((pill) => {
      const isTarget = pill === anchor;
      activeCls.forEach((c) => pill.classList.toggle(c, isTarget));
      inactiveCls.forEach((c) => pill.classList.toggle(c, !isTarget));
    });
  }

  async function navigateSpa(targetHref, pushState, opts) {
    const urlObj = new URL(targetHref, window.location.origin);
    const fullUrl = urlObj.href;
    const preserveScroll = Boolean(opts && opts.preserveScroll);

    applyActiveNavInstant(urlObj.pathname);
    toggleMobileDrawer(false);
    window.startCadonceProgress();

    if (!isSpaEligiblePath(urlObj.pathname)) {
      window.location.href = fullUrl;
      return;
    }

    if (activeNavAbort) activeNavAbort.abort();
    const thisAbort = new AbortController();
    activeNavAbort = thisAbort;

    try {
      const res = await warmFetch(fullUrl);
      if (thisAbort.signal.aborted) return;

      const finalUrlObj = new URL(res.url || fullUrl, window.location.origin);
      if (finalUrlObj.pathname.startsWith("/auth/") || !res.text || res.text.includes('type="importmap"')) {
        window.location.href = res.url || fullUrl;
        return;
      }

      const doc = new DOMParser().parseFromString(res.text, "text/html");
      const nextMain = doc.getElementById("cadonce-main");
      const curMain = document.getElementById("cadonce-main");
      if (!nextMain || !curMain) {
        window.location.href = res.url || fullUrl;
        return;
      }

      document.title = doc.title || document.title;
      clearPageIntervals();
      curMain.innerHTML = nextMain.innerHTML;

      const nextTopLeft = doc.getElementById("cadonce-topbar-left-state");
      const curTopLeft = document.getElementById("cadonce-topbar-left-state");
      if (nextTopLeft && curTopLeft) {
        curTopLeft.innerHTML = nextTopLeft.innerHTML;
      }

      const nextScriptsWrap = doc.getElementById("cadonce-page-scripts");
      const curScriptsWrap = document.getElementById("cadonce-page-scripts");
      if (curScriptsWrap) {
        curScriptsWrap.innerHTML = nextScriptsWrap ? nextScriptsWrap.innerHTML : "";
      }

      applyActiveNavInstant(finalUrlObj.pathname);

      if (pushState) {
        history.pushState({ cadonceSpa: true, url: finalUrlObj.href }, "", finalUrlObj.href);
      }

      if (typeof window.gtag === "function" && window.CADONCE_GA_ID) {
        window.gtag("config", window.CADONCE_GA_ID, {
          page_path: finalUrlObj.pathname + finalUrlObj.search,
          page_location: finalUrlObj.href,
          page_title: doc.title || document.title,
        });
      }

      window.setInterval = function () {
        const id = nativeSetInterval.apply(window, arguments);
        pageIntervals.push(id);
        return id;
      };
      try {
        runInjectedScripts(curMain);
        runInjectedScripts(curScriptsWrap);
      } finally {
        window.setInterval = nativeSetInterval;
      }
      if (!preserveScroll) window.scrollTo(0, 0);
      window.finishCadonceProgress();
    } catch (err) {
      if (!thisAbort.signal.aborted) {
        window.location.href = fullUrl;
      }
    }
  }

  // Render initial breadcrumb path immediately on load
  renderCadonceBreadcrumbs(window.location.pathname);

  // If page is still loading initially when app.js executes, trickle up to 94% until window.load
  if (document.readyState !== "complete") {
    const bar = getBar();
    if (bar) {
      currentWidth = Math.max(currentWidth, 32);
      bar.style.opacity = "1";
      bar.style.width = currentWidth + "%";
      runTrickle(94);
    }
  } else {
    window.finishCadonceProgress();
  }

  window.addEventListener("load", () => {
    window.finishCadonceProgress();
  });

  window.addEventListener("pageshow", (e) => {
    if (e.persisted || document.readyState === "complete") {
      window.finishCadonceProgress();
    }
  });

  window.addEventListener("popstate", () => {
    navigateSpa(window.location.href, false);
  });

  // Pre-warm fetch as soon as finger touches a nav tab or instant pill
  document.addEventListener("touchstart", (e) => {
    const anchor = e.target.closest("#cadonce-bottom-nav a, #mobile-nav-drawer a, #cadonce-sidebar a, [data-instant-group] a");
    if (isTrackableLink(anchor)) {
      const urlObj = new URL(anchor.getAttribute("href"), window.location.origin);
      if (isSpaEligiblePath(urlObj.pathname)) {
        warmFetch(urlObj.href).catch(() => {});
      }
    }
  }, { passive: true });

  document.addEventListener("click", (e) => {
    const anchor = e.target.closest("a");
    if (!anchor) return;
    if (isTrackableLink(anchor, e)) {
      applyInstantGroupActive(anchor);
      const urlObj = new URL(anchor.getAttribute("href"), window.location.origin);
      const preserveScroll = anchor.hasAttribute("data-preserve-scroll") || Boolean(anchor.closest("[data-preserve-scroll]"));
      if (isSpaEligiblePath(urlObj.pathname)) {
        e.preventDefault();
        navigateSpa(urlObj.href, true, { preserveScroll });
      } else {
        applyActiveNavInstant(urlObj.pathname);
        window.startCadonceProgress();
      }
    } else if (anchor.getAttribute("href")?.startsWith("/")) {
      window.startCadonceProgress();
    }
  });

  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (!e.defaultPrevented && form && form.getAttribute("target") !== "_blank") {
      window.startCadonceProgress();
    }
  });

  document.addEventListener("DOMContentLoaded", () => {
    const collapsed = localStorage.getItem("cadonce_sidebar_collapsed") === "1";
    const toggleBtn = document.getElementById("sidebar-toggle-btn");
    if (collapsed) {
      document.body.classList.add("sidebar-collapsed");
      const icon = toggleBtn?.querySelector(".material-symbols-outlined");
      if (icon) icon.textContent = "chevron_right";
    }

    if (toggleBtn) {
      toggleBtn.addEventListener("click", () => {
        document.body.classList.toggle("sidebar-collapsed");
        const isCollapsed = document.body.classList.contains("sidebar-collapsed");
        localStorage.setItem("cadonce_sidebar_collapsed", isCollapsed ? "1" : "0");
        const icon = toggleBtn.querySelector(".material-symbols-outlined");
        if (icon) icon.textContent = isCollapsed ? "chevron_right" : "chevron_left";
      });
    }

    // User dropdown toggle
    const userBtn = document.getElementById("user-menu-btn");
    const userMenu = document.getElementById("user-menu-dropdown");
    if (userBtn && userMenu) {
      userBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        userMenu.classList.toggle("hidden");
        document.getElementById("notif-dropdown")?.classList.add("hidden");
      });
      document.addEventListener("click", () => userMenu.classList.add("hidden"));
    }
  });
})();

function toggleModal(id, open) {
  const el = document.getElementById(id);
  if (!el) return;
  if (open) el.classList.remove("hidden");
  else el.classList.add("hidden");
}

function toggleMobileDrawer(open) {
  toggleModal("mobile-nav-drawer", open);
}
