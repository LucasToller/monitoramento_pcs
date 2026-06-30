(() => {
    const form = document.getElementById("inventoryApprovalForm");
    const selectAll = document.getElementById("inventoryApprovalSelectAll");
    const approve = document.getElementById("inventoryApproveSelected");
    const reject = document.getElementById("inventoryRejectSelected");

    if (form && selectAll && approve && reject) {
        const checkboxes = () => Array.from(form.querySelectorAll(".inventory-approval-checkbox:not(:disabled)"));
        const sync = () => {
            const items = checkboxes();
            const selected = items.filter((item) => item.checked);
            approve.disabled = selected.length === 0;
            reject.disabled = selected.length === 0;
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
            const action = event.submitter?.value === "rejeitar" ? "rejeitar" : "aprovar e aplicar";
            if (!window.confirm(`Deseja ${action} ${count} alteração(ões) selecionada(s)?`)) {
                event.preventDefault();
            }
        });
        sync();
    }

    const filters = document.getElementById("inventoryApprovalFilters");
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