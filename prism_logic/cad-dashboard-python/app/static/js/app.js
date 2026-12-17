(function () {
  let trickleTimer = null;
  let hideTimer = null;
  let currentWidth = 0;
  const prefetched = new Set();

  function getBar() {
    return document.getElementById("cadonce-progress-bar");
  }

  window.startCadonceProgress = function () {
    const bar = getBar();
    if (!bar) return;
    clearInterval(trickleTimer);
    clearTimeout(hideTimer);
    currentWidth = 18;
    bar.style.transition = "width 220ms cubic-bezier(0.4, 0, 0.2, 1), opacity 120ms ease";
    bar.style.opacity = "1";
    bar.style.width = currentWidth + "%";
    trickleTimer = setInterval(() => {
      if (currentWidth < 88) {
        currentWidth += Math.max(1.5, (90 - currentWidth) * 0.14);
        bar.style.width = Math.min(88, currentWidth).toFixed(1) + "%";
      }
    }, 180);
  };

  window.finishCadonceProgress = function () {
    const bar = getBar();
    if (!bar) return;
    clearInterval(trickleTimer);
    if (bar.style.opacity === "1" || currentWidth > 0) {
      bar.style.width = "100%";
      hideTimer = setTimeout(() => {
        bar.style.opacity = "0";
        setTimeout(() => {
          currentWidth = 0;
          bar.style.width = "0%";
        }, 200);
      }, 120);
    }
  };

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

  function prefetchUrl(href) {
    if (!href || !href.startsWith("/") || href.startsWith("/auth/logout") || href.startsWith("/api/")) return;
    if (prefetched.has(href)) return;
    prefetched.add(href);
    const link = document.createElement("link");
    link.rel = "prefetch";
    link.href = href;
    document.head.appendChild(link);
  }

  document.addEventListener("DOMContentLoaded", () => {
    window.finishCadonceProgress();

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

    // Prefetch navigation links on touchstart / hover for faster mobile & desktop switching
    document.querySelectorAll("nav a[href^='/'], #cadonce-sidebar a[href^='/']").forEach((a) => {
      const href = a.getAttribute("href");
      a.addEventListener("touchstart", () => prefetchUrl(href), { passive: true });
      a.addEventListener("mouseenter", () => prefetchUrl(href), { passive: true });
    });
  });

  // Start loading bar immediately on any internal link click
  document.addEventListener("click", (e) => {
    const anchor = e.target.closest("a");
    if (isTrackableLink(anchor, e)) {
      if (anchor.closest("nav") || anchor.closest("#cadonce-sidebar")) {
        anchor.classList.add("nav-tapping");
      }
      window.startCadonceProgress();
    }
  });

  // Start loading bar on form submissions (excluding _blank targets)
  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (!e.defaultPrevented && form && form.getAttribute("target") !== "_blank") {
      window.startCadonceProgress();
    }
  });

  // Clear loading bar when returning via browser Back/Forward cache
  window.addEventListener("pageshow", () => {
    document.querySelectorAll(".nav-tapping").forEach((el) => el.classList.remove("nav-tapping"));
    window.finishCadonceProgress();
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
