(function () {
    'use strict';

    var root = document.documentElement;
    var body = document.body;
    var sidebar = document.getElementById('app-sidebar');
    if (!sidebar) return;

    var STORAGE_KEY = 'cg.appSidebarCollapsed';
    var MOBILE_QUERY = '(max-width: 900px)';

    var desktopToggle = document.querySelector('[data-sidebar-toggle]');
    var openButton = document.querySelector('[data-drawer-open]');
    var closeButton = document.querySelector('[data-drawer-close]');
    var backdrop = document.querySelector('[data-drawer-backdrop]');
    var mobileQuery = window.matchMedia
        ? window.matchMedia(MOBILE_QUERY)
        : { matches: false, addEventListener: null, addListener: null };
    var lastFocusedElement = null;

    /* ---------------------------------------------------------------------
       Desktop collapse state + persistence
       --------------------------------------------------------------------- */

    function readCollapsedState() {
        try {
            return window.localStorage.getItem(STORAGE_KEY) === '1';
        } catch (error) {
            return false;
        }
    }

    function persistCollapsedState(isCollapsed) {
        try {
            window.localStorage.setItem(STORAGE_KEY, isCollapsed ? '1' : '0');
        } catch (error) {
            /* Storage is optional; the state still works for this page. */
        }
    }

    function syncDesktopToggle(isCollapsed) {
        if (!desktopToggle) return;
        var label = isCollapsed ? 'Expand sidebar' : 'Collapse sidebar';
        desktopToggle.setAttribute('aria-expanded', String(!isCollapsed));
        desktopToggle.setAttribute('aria-label', label);
        desktopToggle.setAttribute('title', label);
    }

    function applyCollapsedState(isCollapsed, shouldPersist) {
        root.classList.toggle('sidebar-collapsed', isCollapsed);
        syncDesktopToggle(isCollapsed);
        if (shouldPersist) persistCollapsedState(isCollapsed);
    }

    applyCollapsedState(readCollapsedState(), false);

    if (desktopToggle) {
        desktopToggle.addEventListener('click', function () {
            applyCollapsedState(
                !root.classList.contains('sidebar-collapsed'),
                true
            );
        });
    }

    /* ---------------------------------------------------------------------
       Mobile drawer
       --------------------------------------------------------------------- */

    function isMobileViewport() {
        return Boolean(mobileQuery.matches);
    }

    function isDrawerOpen() {
        return body.classList.contains('drawer-open');
    }

    function getDrawerFocusableElements() {
        return Array.prototype.slice
            .call(sidebar.querySelectorAll('a[href], button:not([disabled])'))
            .filter(function (element) {
                var rect = element.getBoundingClientRect();
                return (
                    rect.width > 0 &&
                    rect.height > 0 &&
                    window.getComputedStyle(element).visibility !== 'hidden'
                );
            });
    }

    function setDrawerOpen(isOpen, restoreFocus) {
        if (isOpen) {
            if (!isMobileViewport() || isDrawerOpen()) return;

            // The drawer is opened from the toolbar button; remember it as the
            // focus return target even when opened via keyboard/script click.
            lastFocusedElement = openButton || document.activeElement;
            body.classList.add('drawer-open');
            if (openButton) openButton.setAttribute('aria-expanded', 'true');

            var focusTarget = closeButton || getDrawerFocusableElements()[0];
            if (focusTarget) {
                focusTarget.focus();
                if (document.activeElement !== focusTarget && window.requestAnimationFrame) {
                    window.requestAnimationFrame(function () {
                        if (isDrawerOpen()) focusTarget.focus();
                    });
                }
            }
            return;
        }

        if (!isDrawerOpen()) return;

        body.classList.remove('drawer-open');
        if (openButton) openButton.setAttribute('aria-expanded', 'false');

        if (restoreFocus) {
            var focusTarget = lastFocusedElement && document.contains(lastFocusedElement)
                ? lastFocusedElement
                : openButton;
            if (focusTarget && typeof focusTarget.focus === 'function') {
                focusTarget.focus();
            }
        }
        lastFocusedElement = null;
    }

    if (openButton) {
        openButton.addEventListener('click', function () {
            setDrawerOpen(!isDrawerOpen(), true);
        });
    }

    if (closeButton) {
        closeButton.addEventListener('click', function () {
            setDrawerOpen(false, true);
        });
    }

    if (backdrop) {
        backdrop.addEventListener('click', function () {
            setDrawerOpen(false, true);
        });
    }

    sidebar.querySelectorAll('a[href]').forEach(function (link) {
        link.addEventListener('click', function () {
            if (isDrawerOpen()) setDrawerOpen(false, false);
        });
    });

    document.addEventListener('keydown', function (event) {
        if (!isDrawerOpen()) return;

        if (event.key === 'Escape') {
            event.preventDefault();
            setDrawerOpen(false, true);
            return;
        }

        if (event.key === 'Tab') {
            var focusable = getDrawerFocusableElements();
            if (!focusable.length) return;

            var first = focusable[0];
            var last = focusable[focusable.length - 1];

            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }
    });

    function handleViewportChange(event) {
        if (!event.matches) {
            setDrawerOpen(false, false);
            if (openButton) openButton.setAttribute('aria-expanded', 'false');
        }
    }

    if (typeof mobileQuery.addEventListener === 'function') {
        mobileQuery.addEventListener('change', handleViewportChange);
    } else if (typeof mobileQuery.addListener === 'function') {
        mobileQuery.addListener(handleViewportChange);
    }

    window.addEventListener('pageshow', function () {
        if (isDrawerOpen()) setDrawerOpen(false, false);
    });
})();
