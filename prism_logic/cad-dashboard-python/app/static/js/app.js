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

function toggleModal(id, open) {
  const el = document.getElementById(id);
  if (!el) return;
  if (open) el.classList.remove("hidden");
  else el.classList.add("hidden");
}

function toggleMobileDrawer(open) {
  toggleModal("mobile-nav-drawer", open);
}
