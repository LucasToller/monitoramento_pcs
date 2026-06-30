(() => {
    const form = document.getElementById("inventoryHealthOccurrencesForm");
    const selectAll = document.getElementById("inventoryHealthSelectAll");
    const resolve = document.getElementById("inventoryResolveSelected");
    if (form && selectAll && resolve) {
        const checkboxes = () => Array.from(form.querySelectorAll(".inventory-health-checkbox:not(:disabled)"));
        const sync = () => {
            const items = checkboxes();
            const selected = items.filter((item) => item.checked);
            resolve.disabled = selected.length === 0;
            selectAll.checked = items.length > 0 && selected.length === items.length;
            selectAll.indeterminate = selected.length > 0 && selected.length < items.length;
        };
        selectAll.addEventListener("change", () => {
            checkboxes().forEach((item) => {
                item.checked = selectAll.checked;
            });
            sync();
        });
        form.addEventListener("change", sync);
        form.addEventListener("submit", (event) => {
            const count = checkboxes().filter((item) => item.checked).length;
            if (!window.confirm(`Marcar ${count} ocorrência(s) como resolvida(s)? Se o problema persistir, a próxima avaliação abrirá uma nova ocorrência.`)) {
                event.preventDefault();
            }
        });
        sync();
    }

    const filters = document.getElementById("inventoryHealthFilters");
    if (!filters) return;
    filters.querySelectorAll("select").forEach((select) => {
        select.addEventListener("change", () => filters.requestSubmit());
    });
    window.setupAutoSubmitSearch?.({
        form: filters,
        input: filters.querySelector("input[name='busca']"),
        delay: 500,
    });
})();