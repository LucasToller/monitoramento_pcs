const PASSWORD_EYE_ICON = `
<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
    <path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"></path>
    <circle cx="12" cy="12" r="3"></circle>
</svg>`;

const PASSWORD_EYE_OFF_ICON = `
<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
    <path d="m3 3 18 18"></path>
    <path d="M10.6 6.2A10.9 10.9 0 0 1 12 6c6 0 9.5 6 9.5 6a16.8 16.8 0 0 1-2.1 2.8"></path>
    <path d="M6.6 6.7C3.9 8.5 2.5 12 2.5 12s3.5 6 9.5 6a9.8 9.8 0 0 0 3.2-.5"></path>
    <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"></path>
</svg>`;

function setupPasswordToggles() {
    document.querySelectorAll("input.js-password-toggle").forEach(input => {
        if (input.closest(".password-field")) return;

        const wrapper = document.createElement("div");
        wrapper.className = "password-field";
        input.parentNode.insertBefore(wrapper, input);
        wrapper.appendChild(input);

        const button = document.createElement("button");
        button.type = "button";
        button.className = "password-toggle-button";
        button.setAttribute("aria-label", "Mostrar senha");
        button.title = "Mostrar senha";
        button.innerHTML = PASSWORD_EYE_ICON;

        button.addEventListener("click", () => {
            const showPassword = input.type === "password";
            input.type = showPassword ? "text" : "password";
            button.classList.toggle("is-visible", showPassword);
            button.setAttribute("aria-label", showPassword ? "Ocultar senha" : "Mostrar senha");
            button.title = showPassword ? "Ocultar senha" : "Mostrar senha";
            button.innerHTML = showPassword ? PASSWORD_EYE_OFF_ICON : PASSWORD_EYE_ICON;
            input.focus({ preventScroll: true });
            const end = input.value.length;
            input.setSelectionRange?.(end, end);
        });

        wrapper.appendChild(button);
    });
}

function resetAuthSubmitButtons() {
    document.querySelectorAll("form.js-auth-form [type='submit']").forEach(button => {
        if (button.dataset.originalLabel) {
            button.textContent = button.dataset.originalLabel;
        }
        button.disabled = false;
        button.classList.remove("is-loading");
    });
}

function setupAuthForms() {
    document.querySelectorAll("form.js-auth-form").forEach(form => {
        form.addEventListener("submit", () => {
            if (!form.checkValidity()) return;
            const button = form.querySelector("[type='submit']");
            if (!button || button.disabled) return;
            button.dataset.originalLabel = button.textContent.trim();
            button.textContent = form.dataset.submittingText || "Processando...";
            button.disabled = true;
            button.classList.add("is-loading");
        });
    });

    window.addEventListener("pageshow", resetAuthSubmitButtons);
}

setupPasswordToggles();
setupAuthForms();