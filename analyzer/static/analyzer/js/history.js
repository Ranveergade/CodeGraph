(function () {
    'use strict';

    var page = document.querySelector('[data-history-page]');
    if (!page) return;

    var rows = Array.prototype.slice.call(page.querySelectorAll('[data-history-row]'));
    var searchInput = page.querySelector('[data-history-search]');
    var filterSelect = page.querySelector('[data-history-filter]');
    var countEl = page.querySelector('[data-history-count]');
    var emptyEl = page.querySelector('[data-history-empty]');

    if (!rows.length || !searchInput || !filterSelect) return;

    function plural(count) {
        return count === 1 ? 'scan' : 'scans';
    }

    function applyFilters() {
        var query = searchInput.value.trim().toLowerCase();
        var mode = filterSelect.value || 'all';
        var visible = 0;

        rows.forEach(function (row) {
            var haystack = (row.dataset.scanSearch || '').toLowerCase();
            var hasFindings = row.dataset.scanFindings === '1';
            var matchesQuery = !query || haystack.indexOf(query) !== -1;
            var matchesFilter =
                mode === 'all' ||
                (mode === 'findings' && hasFindings) ||
                (mode === 'clean' && !hasFindings);

            var show = matchesQuery && matchesFilter;
            row.hidden = !show;
            if (show) visible += 1;
        });

        if (emptyEl) emptyEl.hidden = visible !== 0;

        if (countEl) {
            if (query || mode !== 'all') {
                countEl.textContent = 'Showing ' + visible + ' of ' + rows.length + ' ' + plural(rows.length);
            } else {
                countEl.textContent = rows.length + ' ' + plural(rows.length);
            }
        }
    }

    searchInput.addEventListener('input', applyFilters);
    filterSelect.addEventListener('change', applyFilters);

    searchInput.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && searchInput.value) {
            event.preventDefault();
            searchInput.value = '';
            applyFilters();
        }
    });

    window.addEventListener('pageshow', applyFilters);
    applyFilters();
})();
