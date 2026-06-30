function showComputerCopyToast(message, type = "success") {
    const area = document.getElementById("toastArea");
    if (!area) return;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    area.appendChild(toast);
    setTimeout(() => toast.remove(), 3500);
}

async function copyComputerText(value) {
    if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(value);
        return;
    }

    const textarea = document.createElement("textarea");
    textarea.value = value;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    textarea.style.pointerEvents = "none";
    document.body.appendChild(textarea);
    textarea.select();
    textarea.setSelectionRange(0, textarea.value.length);

    const copied = document.execCommand("copy");
    textarea.remove();
    if (!copied) {
        throw new Error("O navegador não permitiu copiar o texto.");
    }
}

function setupComputerCopyButtons() {
    document.querySelectorAll(".js-copy-computer").forEach(button => {
        button.addEventListener("click", async () => {
            const value = button.dataset.copyValue || "";
            const label = button.dataset.copyLabel || "Dado";
            if (!value) {
                showComputerCopyToast(`${label} não informado.`, "error");
                return;
            }

            try {
                await copyComputerText(value);
                showComputerCopyToast(`${label} copiado.`, "success");
            } catch (error) {
                console.error("Erro ao copiar dado do computador:", error);
                showComputerCopyToast("Não foi possível copiar. Selecione o texto manualmente.", "error");
            }
        });
    });
}

setupComputerCopyButtons();
