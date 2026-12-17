(function () {
  let trickleTimer = null;
  let hideTimer = null;
  let currentWidth = window.__cadonceBarInitialW || 0;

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
    }, 140);
  }

  window.startCadonceProgress = function () {
    const bar = getBar();
    if (!bar) return;
    clearInterval(trickleTimer);
    clearTimeout(hideTimer);
    currentWidth = Math.max(currentWidth, 18);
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
        }, 240);
      }, 220);
    }
  };

  // If page is still loading when app.js executes, continue trickling up to 94% until window.load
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

  function isTrackableLink(anchor, event) {
    if (!anchor) return false;
    if (event && (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0)) return false;
    if (anchor.hasAttribute("download") || anchor.getAttribute("target") === "_blank") return false;
    const href = anchor.getAttribute("href") || "";
    if (!href || href.startsWith("#") || href.startsWith("javascript:") || href.startsWith("mailto:") || href.startsWith("tel:")) return false;
    try {
      const url = new URL(href, window.location.origin);
      if (url.origin !== window.location.origin) return false;
      if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return false;
      return true;
    } catch {
      return false;
    }
  }

  document.addEventListener("click", (e) => {
    const anchor = e.target.closest("a");
    if (isTrackableLink(anchor, e)) {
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
