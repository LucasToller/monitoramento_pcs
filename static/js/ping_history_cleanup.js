function setupPingHistoryCleanup() {
    const form = document.querySelector("[data-ping-cleanup-form]");
    if (!form) return;

    const modeInput = form.querySelector("[data-cleanup-mode-input]");
    const confirmationInput = form.querySelector("[data-cleanup-confirmation-input]");
    if (!modeInput || !confirmationInput) return;

    const periodStart = form.dataset.periodStart || "o início selecionado";
    const periodEnd = form.dataset.periodEnd || "o fim selecionado";
    const sourceLabel = form.dataset.sourceLabel || "relatório";

    document.querySelectorAll(".js-clean-ping-history").forEach(button => {
        button.addEventListener("click", () => {
            const mode = button.dataset.cleanupMode || "";
            let expected = "";
            let message = "";

            if (mode === "anteriores") {
                expected = "EXCLUIR ANTERIORES";
                message = `Esta ação remove permanentemente as amostras anteriores a ${periodStart}, respeitando os demais filtros da tela ${sourceLabel}. Digite ${expected} para confirmar:`;
            } else if (mode === "periodo") {
                expected = "EXCLUIR PERIODO";
                message = `Esta ação remove permanentemente as amostras entre ${periodStart} e ${periodEnd}, respeitando todos os filtros atuais. Digite ${expected} para confirmar:`;
            } else if (mode === "todos") {
                expected = "EXCLUIR TODOS";
                message = `Esta ação remove todo o histórico de amostras de ping dos dois relatórios. A coleta continuará gravando novas amostras automaticamente. Digite ${expected} para confirmar:`;
            } else {
                return;
            }

            const confirmation = (window.prompt(message) || "").trim().toUpperCase();
            if (confirmation !== expected) return;

            modeInput.value = mode;
            confirmationInput.value = confirmation;
            button.disabled = true;
            form.requestSubmit();
        });
    });
}

setupPingHistoryCleanup();