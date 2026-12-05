const siteTexts = {
    // Navigation Bar
    navLineups: "Lineups",
    navScanner: "AI Scanner",
    navFavorites: "Favorites",
    navCrosshairs: "Crosshairs",
    navNews: "News",
    navVideos: "Videos",
    navSubmit: "Submit",

    // Home Page
    homeLineupsTitle: "Latest AI-Scanned Lineups",
    homeCrosshairsTitle: "Popular Crosshairs",
    homeNewsTitle: "Latest News",
    homeVideosTitle: "Latest Videos",

    // Favorites Page
    favoritesTitle: "My Saved Lineups",
    favoritesEmpty: "You haven't saved any lineups yet. Go click some hearts!",

    // Crosshairs Page
    crosshairsTitle: "Pro & Community Crosshairs",
    crosshairCopyBtn: "Copy Code",
    crosshairCopiedAlert: "Crosshair code copied to clipboard!",

    // Lineup Page
    lineupSelectMap: "Select a Map",
    lineupSelectAgent: "Select an Agent",
    lineupBackToMaps: "← Back to Maps",
    lineupBackToAgents: "← Back to Agents",
    lineupGuideTitle: "Map Guide",
    lineupGuideDesc:
        "1. <b>Gold pins</b> show where the lineup <b>lands</b>; <b>Green pins</b> show where you <b>shoot from</b>.<br>" +
        "2. <b>Hover</b> any pin to preview trajectory arrows.<br>" +
        "3. <b>Click</b> to lock, then pick a connected pin to watch the exact timestamped clip + Stand/Aim/Land screenshots.<br><br>" +
        "<i>Tip: Click <b>Edit Pins</b> (or press <code>Ctrl+Shift+D</code>) to drag any AI pin right on the map.</i>",
    lineupTargetLocked: "Target Locked",
    lineupSelectGreenPin: "Click a green shooting-spot pin on the map to view the exact clip, Stand/Aim/Land frames, and charge/bounce setup.",
    lineupOriginLocked: "Standing Spot Locked",
    lineupSelectGoldPin: "Click a gold landing pin to view the exact lineup setup from this spot.",
    lineupNoVideo: "No video clip linked yet.",

    // News Page
    newsTitle: "Valorant Updates & News",
    newsReadMore: "Read More",

    // Videos Page
    videosTitle: "Latest Community Videos",
    videosLoading: "CONNECTING TO YOUTUBE...",

    // Submit Page
    submitPageTitle: "Submit or Report",
    submitFormTitle: "Submission Form",
    submitLabelType: "Submission Type",
    submitLabelTitle: "Title",
    submitLabelUser: "Username",
    submitLabelDesc: "Description",
    submitLabelVideo: "Video / Image Link",
    submitLabelCheck: "I agree that my submitted data and IP address will be transferred and stored.",
    submitBtn: "Send Submission",
    submitSuccess: "Successfully sent! Thank you.",
    submitError: "An error occurred. Please try again.",

    // Footer
    footerText: "BETA 2.0 · AI YOUTUBE LINEUP SCANNER"
};

document.addEventListener("DOMContentLoaded", () => {
    const elements = document.querySelectorAll("[data-text]");
    elements.forEach(el => {
        const key = el.getAttribute("data-text");
        if (siteTexts[key]) {
            if ((el.tagName === "INPUT" && el.type === "submit") || el.tagName === "BUTTON") {
                el.innerText = siteTexts[key];
            } else {
                el.innerHTML = siteTexts[key];
            }
        }
    });
});

// GLOBAL FAVORITES ENGINE
window.toggleFavorite = function(id, event, element) {
    if (event) event.stopPropagation();

    let favs = JSON.parse(localStorage.getItem('lineup_favs') || '[]');

    if (favs.includes(id)) {
        favs = favs.filter(f => f !== id);
        if (element) element.innerText = '🤍';
    } else {
        favs.push(id);
        if (element) element.innerText = '💛';
    }

    localStorage.setItem('lineup_favs', JSON.stringify(favs));

    if (window.location.pathname.includes("favorites.html")) {
        location.reload();
    }
};

window.isFavorite = function(id) {
    let favs = JSON.parse(localStorage.getItem('lineup_favs') || '[]');
    return favs.includes(id);
};
