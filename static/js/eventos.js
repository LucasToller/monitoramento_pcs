function setupEventFilters() {
    const form = document.getElementById("eventFilters");
    if (!form) return;

    const search = document.getElementById("filterText");
    window.setupAutoSubmitSearch?.({ form, input: search, delay: 800 });

    ["filterCategoria", "filterSetor", "filterStatus", "filterTipoEvento", "filterDataInicio", "filterDataFim", "filterOrdem"]
        .forEach(id => document.getElementById(id)?.addEventListener("change", () => form.requestSubmit()));
}

function setupEventSelection() {
    const selectAll = document.getElementById("selectAllEvents");
    const checkboxes = Array.from(document.querySelectorAll(".event-row-checkbox"));
    const counter = document.getElementById("selectedEventsCount");

    const updateCounter = () => {
        const selected = checkboxes.filter(item => item.checked).length;
        if (counter) counter.textContent = `${selected} selecionado${selected === 1 ? "" : "s"}`;
        if (selectAll) {
            selectAll.checked = checkboxes.length > 0 && selected === checkboxes.length;
            selectAll.indeterminate = selected > 0 && selected < checkboxes.length;
        }
    };

    selectAll?.addEventListener("change", () => {
        checkboxes.forEach(item => { item.checked = selectAll.checked; });
        updateCounter();
    });
    checkboxes.forEach(item => item.addEventListener("change", updateCounter));
    updateCounter();
}

function setupEventDeletion() {
    const form = document.getElementById("eventDeleteForm");
    const modeInput = document.getElementById("eventDeleteMode");
    const confirmationInput = document.getElementById("eventDeleteConfirmation");
    if (!form || !modeInput || !confirmationInput) return;

    document.querySelectorAll(".js-delete-events").forEach(button => {
        button.addEventListener("click", () => {
            const mode = button.dataset.deleteMode || "";
            let confirmation = "";

            if (mode === "selecionados") {
                const selected = document.querySelectorAll(".event-row-checkbox:checked").length;
                if (!selected) {
                    window.alert("Selecione pelo menos um evento.");
                    return;
                }
                if (!window.confirm(`Excluir permanentemente ${selected} evento(s) selecionado(s)?`)) return;
                confirmation = "EXCLUIR";
            } else if (mode === "filtrados") {
                confirmation = window.prompt("Esta ação exclui todos os eventos que correspondem aos filtros e ao período atuais. Digite EXCLUIR FILTRADOS para confirmar:") || "";
                if (confirmation.trim().toUpperCase() !== "EXCLUIR FILTRADOS") return;
            } else if (mode === "todos") {
                confirmation = window.prompt("Esta ação remove todo o histórico de eventos do banco. Digite EXCLUIR TODOS para confirmar:") || "";
                if (confirmation.trim().toUpperCase() !== "EXCLUIR TODOS") return;
            } else {
                return;
            }

            modeInput.value = mode;
            confirmationInput.value = confirmation.trim().toUpperCase();
            button.disabled = true;
            form.requestSubmit();
        });
    });
}

setupEventFilters();
setupEventSelection();
setupEventDeletion();
function setupEventExportMenu() {
    document.addEventListener("click", event => {
        const menu = document.getElementById("eventExportMenu");
        if (menu?.open && !menu.contains(event.target)) menu.removeAttribute("open");
    });
}

setupEventExportMenu();