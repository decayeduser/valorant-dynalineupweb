// Global UI helpers, favorites storage, toast notifications, and hidden admin shortcut.

const siteTexts = {
    footerText: "VALOLINEUP · TACTICAL UTILITY ATLAS · FAN-MADE PROJECT"
};

window.showToast = function (message) {
    let el = document.getElementById("global-toast");
    if (!el) {
        el = document.createElement("div");
        el.id = "global-toast";
        el.className = "toast-banner";
        document.body.appendChild(el);
    }
    el.innerText = message;
    el.classList.add("show");
    clearTimeout(window.__toastTimer);
    window.__toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
};

window.toggleFavorite = function (id, event, element) {
    if (event) event.stopPropagation();
    let favs = JSON.parse(localStorage.getItem("lineup_favs") || "[]");
    if (favs.includes(id)) {
        favs = favs.filter((f) => f !== id);
        if (element) element.innerText = "🤍";
        window.showToast("Removed from favorites");
    } else {
        favs.push(id);
        if (element) element.innerText = "💛";
        window.showToast("Saved to favorites");
    }
    localStorage.setItem("lineup_favs", JSON.stringify(favs));
    if (window.location.pathname.includes("favorites.html")) {
        location.reload();
    }
};

window.isFavorite = function (id) {
    const favs = JSON.parse(localStorage.getItem("lineup_favs") || "[]");
    return favs.includes(id);
};

// Hidden Admin Scanner shortcut: Ctrl + Shift + A (never exposed in public navigation)
document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "a") {
        e.preventDefault();
        window.location.href = "scanner.html";
    }
});
