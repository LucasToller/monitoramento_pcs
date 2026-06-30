(function setupSearchUtilities(global) {
    "use strict";

    const focusStoragePrefix = "monitoramento-search-focus:";

    function normalizeSearchText(value) {
        let text = String(value ?? "");
        try {
            text = text.normalize("NFKD");
        } catch (_error) {
            // Navegadores antigos continuam com a comparação sem decomposição Unicode.
        }
        return text
            .replace(/[\u0300-\u036f]/g, "")
            .toLocaleLowerCase("pt-BR")
            .replace(/\s+/g, " ")
            .trim();
    }

    function searchTerms(value) {
        const normalized = normalizeSearchText(value);
        return normalized ? normalized.split(" ").filter(Boolean) : [];
    }

    function matchesSearchText(value, query) {
        const terms = searchTerms(query);
        if (!terms.length) return true;
        const searchable = normalizeSearchText(value);
        return terms.every(term => searchable.includes(term));
    }

    function focusStorageKey(form, input) {
        return `${focusStoragePrefix}${window.location.pathname}:${form.id || "form"}:${input.name || input.id || "q"}`;
    }

    function restoreSearchFocus(form, input) {
        const key = focusStorageKey(form, input);
        let saved = null;
        try {
            saved = JSON.parse(window.sessionStorage.getItem(key) || "null");
            window.sessionStorage.removeItem(key);
        } catch (_error) {
            saved = null;
        }
        if (!saved || saved.path !== window.location.pathname) return;

        window.setTimeout(() => {
            input.focus({ preventScroll: true });
            const savedPosition = Number(saved.position);
            const position = Math.min(
                Number.isFinite(savedPosition) ? savedPosition : input.value.length,
                input.value.length,
            );
            if (typeof input.setSelectionRange === "function") {
                input.setSelectionRange(position, position);
            }
        }, 0);
    }

    function rememberSearchFocus(form, input) {
        const key = focusStorageKey(form, input);
        try {
            window.sessionStorage.setItem(key, JSON.stringify({
                path: window.location.pathname,
                position: input.selectionStart ?? input.value.length,
            }));
        } catch (_error) {
            // A busca continua funcionando mesmo quando o armazenamento está bloqueado.
        }
    }

    function setupAutoSubmitSearch({ form, input, delay = 800 }) {
        if (!form || !input) return null;

        let timer = null;
        let composing = false;
        let submitting = false;
        let lastSubmitted = normalizeSearchText(input.value);

        const submit = ({ force = false } = {}) => {
            window.clearTimeout(timer);
            if (submitting || composing) return;

            const normalized = normalizeSearchText(input.value);
            if (!force && normalized === lastSubmitted) return;

            submitting = true;
            lastSubmitted = normalized;
            rememberSearchFocus(form, input);
            form.requestSubmit();
        };

        const schedule = () => {
            window.clearTimeout(timer);
            if (composing) return;

            const rawValue = input.value || "";
            // Não recarrega a página no instante em que o usuário digita um espaço
            // entre palavras; aguarda o próximo caractere ou o Enter.
            if (/\s$/.test(rawValue) && rawValue.trim()) return;

            timer = window.setTimeout(() => submit(), delay);
        };

        input.addEventListener("compositionstart", () => {
            composing = true;
            window.clearTimeout(timer);
        });
        input.addEventListener("compositionend", () => {
            composing = false;
            schedule();
        });
        input.addEventListener("input", schedule);
        input.addEventListener("search", schedule);
        input.addEventListener("keydown", event => {
            if (event.key !== "Enter" || composing) return;
            event.preventDefault();
            submit({ force: true });
        });

        restoreSearchFocus(form, input);
        return { submit, schedule };
    }

    global.normalizeSearchText = normalizeSearchText;
    global.searchTerms = searchTerms;
    global.matchesSearchText = matchesSearchText;
    global.setupAutoSubmitSearch = setupAutoSubmitSearch;
})(window);