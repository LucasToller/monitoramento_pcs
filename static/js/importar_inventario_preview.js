(function () {
    const searchInput = document.getElementById("importPreviewSearch");
    const actionSelect = document.getElementById("importPreviewAction");
    const rows = Array.from(document.querySelectorAll("[data-import-row]"));
    const count = document.getElementById("importPreviewVisibleCount");
    const emptyRow = document.getElementById("importPreviewEmpty");

    if (!searchInput || !actionSelect || !rows.length) return;

    function applyFilters() {
        const query = searchInput.value || "";
        const action = actionSelect.value;
        let visible = 0;

        rows.forEach((row) => {
            const matchesQuery = window.matchesSearchText
                ? window.matchesSearchText(row.dataset.search || "", query)
                : !query || (row.dataset.search || "").toLowerCase().includes(query.trim().toLowerCase());
            const matchesAction = !action || row.dataset.action === action;
            const show = matchesQuery && matchesAction;
            row.hidden = !show;
            if (show) visible += 1;
        });

        if (count) count.textContent = String(visible);
        if (emptyRow) emptyRow.hidden = visible !== 0;
    }

    searchInput.addEventListener("input", applyFilters);
    actionSelect.addEventListener("change", applyFilters);
})();