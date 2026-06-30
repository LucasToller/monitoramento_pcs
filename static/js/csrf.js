(function () {
    const meta = document.querySelector('meta[name="csrf-token"]');
    const token = meta ? meta.getAttribute("content") : "";
    if (!token) return;

    function isMutatingMethod(method) {
        return ["POST", "PUT", "PATCH", "DELETE"].includes(String(method || "GET").toUpperCase());
    }

    function isSameOriginUrl(input) {
        try {
            const url = typeof input === "string" ? new URL(input, window.location.origin) : new URL(input.url, window.location.origin);
            return url.origin === window.location.origin;
        } catch (_err) {
            return true;
        }
    }

    function ensureHiddenToken(form) {
        if (!form || String(form.method || "GET").toUpperCase() !== "POST") return;
        let input = form.querySelector('input[name="csrf_token"]');
        if (!input) {
            input = document.createElement("input");
            input.type = "hidden";
            input.name = "csrf_token";
            form.appendChild(input);
        }
        input.value = token;
    }

    document.querySelectorAll("form").forEach(ensureHiddenToken);
    document.addEventListener("submit", function (event) {
        ensureHiddenToken(event.target);
    }, true);

    const originalFetch = window.fetch;
    if (typeof originalFetch === "function") {
        window.fetch = function (input, init) {
            const options = init ? { ...init } : {};
            const method = options.method || (input && input.method) || "GET";

            if (isMutatingMethod(method) && isSameOriginUrl(input)) {
                const headers = new Headers(options.headers || (input && input.headers) || {});
                if (!headers.has("X-CSRFToken")) {
                    headers.set("X-CSRFToken", token);
                }
                options.headers = headers;
            }

            return originalFetch(input, options);
        };
    }
})();