(function () {
    "use strict";

    var activeWrap = null;
    var isSyncing = false;
    var scrollbar = document.createElement("div");
    var inner = document.createElement("div");

    scrollbar.className = "floating-table-scrollbar";
    inner.className = "floating-table-scrollbar-inner";
    scrollbar.appendChild(inner);
    document.body.appendChild(scrollbar);

    function getScrollableTables() {
        return Array.prototype.slice.call(document.querySelectorAll(".table-wrap"))
            .filter(function (wrap) {
                return wrap.scrollWidth > wrap.clientWidth + 2;
            });
    }

    function isVisibleInViewport(element) {
        var rect = element.getBoundingClientRect();
        return rect.bottom > 80 && rect.top < window.innerHeight - 20;
    }

    function pickActiveWrap() {
        var candidates = getScrollableTables().filter(isVisibleInViewport);
        if (!candidates.length) {
            return null;
        }

        if (activeWrap && candidates.indexOf(activeWrap) !== -1) {
            return activeWrap;
        }

        var viewportMiddle = window.innerHeight / 2;
        candidates.sort(function (a, b) {
            var aRect = a.getBoundingClientRect();
            var bRect = b.getBoundingClientRect();
            var aDistance = Math.abs((aRect.top + aRect.bottom) / 2 - viewportMiddle);
            var bDistance = Math.abs((bRect.top + bRect.bottom) / 2 - viewportMiddle);
            return aDistance - bDistance;
        });
        return candidates[0];
    }

    function updateScrollbar() {
        activeWrap = pickActiveWrap();

        if (!activeWrap) {
            scrollbar.style.display = "none";
            document.body.classList.remove("has-floating-table-scrollbar");
            return;
        }

        var rect = activeWrap.getBoundingClientRect();
        var left = Math.max(rect.left, 0);
        var right = Math.min(rect.right, window.innerWidth);
        var width = Math.max(right - left, 0);

        if (width <= 0) {
            scrollbar.style.display = "none";
            document.body.classList.remove("has-floating-table-scrollbar");
            return;
        }

        inner.style.width = activeWrap.scrollWidth + "px";
        scrollbar.style.left = left + "px";
        scrollbar.style.width = width + "px";
        scrollbar.style.display = "block";
        document.body.classList.add("has-floating-table-scrollbar");

        if (!isSyncing) {
            scrollbar.scrollLeft = activeWrap.scrollLeft;
        }
    }

    function bindWrapEvents() {
        getScrollableTables().forEach(function (wrap) {
            if (wrap.dataset.floatingScrollbarBound === "1") {
                return;
            }
            wrap.dataset.floatingScrollbarBound = "1";

            wrap.addEventListener("mouseenter", function () {
                activeWrap = wrap;
                updateScrollbar();
            });

            wrap.addEventListener("scroll", function () {
                if (!activeWrap || activeWrap !== wrap || isSyncing) {
                    return;
                }
                isSyncing = true;
                scrollbar.scrollLeft = wrap.scrollLeft;
                isSyncing = false;
            }, { passive: true });
        });
    }

    scrollbar.addEventListener("scroll", function () {
        if (!activeWrap || isSyncing) {
            return;
        }
        isSyncing = true;
        activeWrap.scrollLeft = scrollbar.scrollLeft;
        isSyncing = false;
    }, { passive: true });

    function refresh() {
        bindWrapEvents();
        updateScrollbar();
    }

    window.addEventListener("resize", refresh);
    window.addEventListener("scroll", refresh, { passive: true });
    document.addEventListener("DOMContentLoaded", refresh);
    setTimeout(refresh, 300);
})();