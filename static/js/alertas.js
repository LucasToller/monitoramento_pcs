function setupAlertSelection(selectAllId, checkboxSelector, counterId) {
    const selectAll = document.getElementById(selectAllId);
    const checkboxes = Array.from(document.querySelectorAll(checkboxSelector));
    const counter = document.getElementById(counterId);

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

function setupAlertDeletion(options) {
    const form = document.getElementById(options.formId);
    const modeInput = document.getElementById(options.modeInputId);
    const confirmationInput = document.getElementById(options.confirmationInputId);
    if (!form || !modeInput || !confirmationInput) return;

    document.querySelectorAll(options.buttonSelector).forEach(button => {
        button.addEventListener("click", () => {
            const mode = button.dataset.deleteMode || "";
            let confirmation = "";

            if (mode === "selecionados") {
                const selected = document.querySelectorAll(`${options.checkboxSelector}:checked`).length;
                if (!selected) {
                    window.alert(options.emptyMessage);
                    return;
                }
                if (!window.confirm(options.selectedConfirmation(selected))) return;
                confirmation = "EXCLUIR";
            } else if (mode === options.bulkMode) {
                confirmation = window.prompt(options.bulkPrompt) || "";
                if (confirmation.trim().toUpperCase() !== options.bulkConfirmation) return;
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

setupAlertSelection(
    "selectAllResolvedIncidents",
    ".alert-incident-checkbox",
    "selectedIncidentsCount",
);
setupAlertSelection(
    "selectAllFinalizedNotifications",
    ".alert-notification-checkbox",
    "selectedNotificationsCount",
);

setupAlertDeletion({
    formId: "alertIncidentDeleteForm",
    modeInputId: "alertIncidentDeleteMode",
    confirmationInputId: "alertIncidentDeleteConfirmation",
    buttonSelector: ".js-delete-alert-incidents",
    checkboxSelector: ".alert-incident-checkbox",
    emptyMessage: "Selecione pelo menos um incidente recuperado ou encerrado.",
    selectedConfirmation: selected => `Excluir permanentemente ${selected} incidente(s) selecionado(s)? As notificações vinculadas serão preservadas.`,
    bulkMode: "resolvidos",
    bulkPrompt: "Esta ação remove todos os incidentes recuperados e encerrados sem notificações pendentes. Alertas ativos, em observação e com fila pendente serão preservados. Digite EXCLUIR RESOLVIDOS para confirmar:",
    bulkConfirmation: "EXCLUIR RESOLVIDOS",
});

setupAlertDeletion({
    formId: "alertNotificationDeleteForm",
    modeInputId: "alertNotificationDeleteMode",
    confirmationInputId: "alertNotificationDeleteConfirmation",
    buttonSelector: ".js-delete-alert-notifications",
    checkboxSelector: ".alert-notification-checkbox",
    emptyMessage: "Selecione pelo menos um registro finalizado.",
    selectedConfirmation: selected => `Excluir permanentemente ${selected} registro(s) do histórico de notificações e testes?`,
    bulkMode: "finalizadas",
    bulkPrompt: "Esta ação remove todo o histórico finalizado de notificações e testes. Itens pendentes da fila serão preservados. Digite EXCLUIR HISTORICO para confirmar:",
    bulkConfirmation: "EXCLUIR HISTORICO",
});