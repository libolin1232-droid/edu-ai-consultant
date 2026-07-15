(function syncRoleNavigation() {
  const managerRoles = new Set(["consultant_manager", "principal", "admin"]);

  function setVisibility(user) {
    const allowed = managerRoles.has(user?.role);
    document.querySelectorAll(".manager-only").forEach((item) => {
      item.classList.toggle("hidden", !allowed);
    });
    document.querySelectorAll(".admin-only").forEach((item) => {
      item.classList.toggle("hidden", user?.role !== "admin");
    });
  }

  setVisibility(null);
  const token = localStorage.getItem("eduAiToken") || "";
  if (!token) return;

  fetch("/api/v1/users/me", {
    headers: { Authorization: `Bearer ${token}` },
  })
    .then((response) => (response.ok ? response.json() : null))
    .then((user) => {
      if (localStorage.getItem("eduAiToken") !== token) {
        setVisibility(null);
        return;
      }
      if (user) localStorage.setItem("eduAiUser", JSON.stringify(user));
      setVisibility(user);
    })
    .catch(() => setVisibility(null));
})();
