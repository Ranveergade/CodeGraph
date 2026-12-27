(function () {
    'use strict';

    var page = document.querySelector('[data-graph-page]');
    if (!page) return;

    var statusEl = document.getElementById('network-status');

    function showStatus(message, isError) {
        if (!statusEl) return;
        statusEl.textContent = message || '';
        statusEl.style.display = message ? 'flex' : 'none';
        statusEl.classList.toggle('network-status-error', !!isError);
    }

    function notify(message, type) {
        if (typeof window.cgToast === 'function') {
            window.cgToast(message, type || 'info');
        }
    }

    function escapeHtml(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function closestWithin(node, selector, boundary) {
        var current = node;
        while (current && current !== boundary && current.nodeType === 1) {
            if (typeof current.matches === 'function' && current.matches(selector)) return current;
            current = current.parentElement;
        }
        if (current && current !== boundary && current.nodeType === 1 && typeof current.matches === 'function' && current.matches(selector)) {
            return current;
        }
        return null;
    }

    function setText(el, value) {
        if (el) el.textContent = value == null ? '' : String(value);
    }

    function setById(id, value) {
        setText(document.getElementById(id), value);
    }

    // ------------------------------------------------------------------
    // Graph data
    // ------------------------------------------------------------------

    var dataEl = document.getElementById('graph-data');
    if (!dataEl) {
        showStatus('Could not read the scan data for this graph. Try re-running the scan.', true);
        return;
    }

    var raw;
    try {
        raw = JSON.parse(dataEl.textContent || '{}');
    } catch (error) {
        console.error('CodeGraph: failed to parse graph data', error);
        showStatus('Could not read the scan data for this graph. Try re-running the scan.', true);
        return;
    }
    if (!raw || typeof raw !== 'object') raw = {};

    var stats = raw.stats && typeof raw.stats === 'object' ? raw.stats : {};

    function statValue(value) {
        if (value === undefined || value === null || value === '') return '—';
        return String(value);
    }

    setById('stat-files', statValue(stats.total_files));
    setById('stat-nodes', statValue(stats.total_nodes));
    setById('stat-edges', statValue(stats.total_edges));
    setById('stat-dead', statValue(stats.dead_code_count));
    setById('stat-cycles', statValue(stats.cycle_count));

    var cycles = Array.isArray(stats.cycles) ? stats.cycles : [];
    var cyclesBlock = document.getElementById('cycles-block');
    var cyclesList = document.getElementById('cycles-list');
    if (cyclesBlock && cyclesList && cycles.length) {
        cyclesBlock.hidden = false;
        cycles.forEach(function (cycle) {
            var item = document.createElement('div');
            item.className = 'cycle-item';
            item.textContent = Array.isArray(cycle) ? cycle.join(' → ') : String(cycle);
            cyclesList.appendChild(item);
        });
    }

    var rawNodes = (Array.isArray(raw.nodes) ? raw.nodes : []).filter(function (node) {
        return node && typeof node === 'object' && node.id !== undefined && node.id !== null;
    });
    var nodesById = Object.create(null);
    rawNodes.forEach(function (node) {
        nodesById[String(node.id)] = node;
    });

    var rawEdges = (Array.isArray(raw.edges) ? raw.edges : []).filter(function (edge) {
        return edge && typeof edge === 'object'
            && nodesById[String(edge.source)]
            && nodesById[String(edge.target)];
    });

    if (!rawNodes.length) {
        showStatus('No nodes were found in this scan.', false);
        return;
    }

    if (typeof vis === 'undefined' || !vis
        || typeof vis.DataSet !== 'function' || typeof vis.Network !== 'function') {
        console.error('CodeGraph: vis-network failed to load (check network/CDN access).');
        showStatus('The graph library failed to load — check your internet connection and reload the page.', true);
        return;
    }

    var container = document.getElementById('network');
    if (!container) {
        showStatus('Something went wrong rendering the graph. See the browser console for details.', true);
        return;
    }

    // ------------------------------------------------------------------
    // Visual identity (v2 tokens)
    // ------------------------------------------------------------------

    var TYPE_COLOR = {
        file: '#666661',
        model: '#9270F5',
        class: '#4C8DFF',
        view: '#35A875',
        function: '#E8B94F',
        method: '#1D6B4A',
        url: '#FF6B35',
        test: '#999994',
    };
    var TYPE_SHAPE = {
        file: 'box',
        model: 'diamond',
        class: 'ellipse',
        view: 'ellipse',
        function: 'dot',
        method: 'dot',
        url: 'triangle',
        test: 'dot',
    };
    var EDGE_COLOR = {
        import: '#4C8DFF',
        call: '#666661',
        inherit: '#9270F5',
        relation: '#5B3DB5',
        url: '#35A875',
        contains: '#999994',
    };

    var FONT_FACE = 'Inter, "Segoe UI", sans-serif';
    var BASE_FONT = { color: '#333330', size: 12, face: FONT_FACE };
    var MATCH_FONT = { color: '#151515', size: 14, face: FONT_FACE };
    var DIM_FONT = { color: '#999994', size: 11, face: FONT_FACE };
    var MIN_ZOOM = 0.25;
    var MAX_ZOOM = 4;
    var FIT_MIN_ZOOM = 0.35;
    var FIT_MAX_ZOOM = 1.55;

    function cloneFont(font) {
        return { color: font.color, size: font.size, face: font.face };
    }

    var motionQuery = window.matchMedia
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : { matches: false };

    function reducedMotion() {
        return !!(motionQuery && motionQuery.matches);
    }

    function animOptions(extra) {
        if (reducedMotion()) return false;
        var options = { duration: 300, easingFunction: 'easeInOutQuad' };
        if (extra) {
            Object.keys(extra).forEach(function (key) { options[key] = extra[key]; });
        }
        return options;
    }

    function nodeTitle(node) {
        return escapeHtml(node.label == null ? node.id : node.label)
            + ' · ' + escapeHtml(node.type || 'node');
    }

    function buildVisNode(node) {
        var color = TYPE_COLOR[node.type] || '#666661';
        var size = node.type === 'file' ? 22 : (node.type === 'method' ? 11 : 16);
        var border = node.dead ? '#E45B5B' : (node.in_cycle ? '#E8B94F' : color);
        return {
            id: node.id,
            label: node.label == null ? String(node.id) : String(node.label),
            title: nodeTitle(node),
            shape: TYPE_SHAPE[node.type] || 'dot',
            size: size,
            font: cloneFont(BASE_FONT),
            color: {
                background: color,
                border: border,
                highlight: { background: color, border: '#151515' },
                hover: { background: color, border: '#151515' },
            },
            borderWidth: (node.dead || node.in_cycle) ? 3.5 : 1.5,
            shapeProperties: { borderDashes: node.in_cycle ? [4, 3] : false },
            _type: node.type,
        };
    }

    function buildVisEdge(edge, index) {
        var color = EDGE_COLOR[edge.type] || '#666661';
        var built = {
            id: 'e' + index,
            from: edge.source,
            to: edge.target,
            color: {
                color: edge.in_cycle ? '#E8B94F' : color,
                opacity: edge.type === 'contains' ? 0.45 : 0.85,
                highlight: edge.in_cycle ? '#E8B94F' : '#151515',
                hover: edge.in_cycle ? '#E8B94F' : '#151515',
            },
            width: edge.in_cycle ? 3.2 : 1.5,
            dashes: edge.type === 'contains' ? [2, 3] : (edge.type === 'inherit' ? [6, 4] : false),
            arrows: edge.type === 'import' ? '' : 'to',
            smooth: { type: 'continuous' },
            _type: edge.type,
            hidden: edge.type === 'contains',
        };
        if (edge.label) built.title = escapeHtml(edge.label);
        return built;
    }

    var visNodes;
    var visEdges;
    var network;

    try {
        visNodes = new vis.DataSet(rawNodes.map(buildVisNode));
        visEdges = new vis.DataSet(rawEdges.map(function (edge, index) {
            return buildVisEdge(edge, index);
        }));

        var networkOptions = {
            physics: {
                enabled: true,
                solver: 'forceAtlas2Based',
                forceAtlas2Based: {
                    theta: 0.5,
                    gravitationalConstant: -38,
                    centralGravity: 0.085,
                    springLength: 60,
                    springConstant: 0.11,
                    damping: 0.6,
                    avoidOverlap: 0.9,
                },
                maxVelocity: 28,
                minVelocity: 0.2,
                timestep: 0.35,
                adaptiveTimestep: false,
                stabilization: {
                    enabled: true,
                    iterations: 420,
                    updateInterval: 25,
                    fit: false,
                },
            },
            interaction: {
                hover: true,
                tooltipDelay: 120,
                zoomSpeed: 0.8,
            },
            layout: { improvedLayout: true, randomSeed: 17 },
        };

        network = new vis.Network(
            container,
            { nodes: visNodes, edges: visEdges },
            networkOptions
        );
        showStatus('');
    } catch (error) {
        console.error('CodeGraph: failed to render the network graph', error);
        showStatus('Something went wrong rendering the graph. See the browser console for details.', true);
        return;
    }

    // ------------------------------------------------------------------
    // DOM references and state
    // ------------------------------------------------------------------

    var panel = document.getElementById('detail-panel');
    var bodyEl = document.querySelector('[data-graph-body]');
    var controlsEl = document.getElementById('graph-controls');
    var searchInput = document.getElementById('search-input');
    var searchClear = document.getElementById('search-clear');
    var searchSummary = document.querySelector('[data-search-summary]');
    var typeSummary = document.querySelector('[data-type-summary]');
    var edgeSummary = document.querySelector('[data-edge-summary]');
    var typeToggles = Array.prototype.slice.call(document.querySelectorAll('.type-toggle'));
    var edgeToggles = Array.prototype.slice.call(document.querySelectorAll('.edge-toggle'));
    var zoomLevelEl = document.getElementById('zoom-level');
    var contextMenu = document.querySelector('[data-graph-context-menu]');
    var filtersToggle = document.querySelector('[data-graph-filters-toggle]');
    var filtersClose = document.querySelector('[data-graph-filters-close]');
    var filtersBackdrop = document.querySelector('[data-graph-filters-backdrop]');
    var detailToggle = document.getElementById('btn-detail-toggle');
    var detailBackdrop = document.querySelector('[data-detail-backdrop]');
    var detailDrawerQuery = window.matchMedia
        ? window.matchMedia('(max-width: 820px)')
        : { matches: false, addEventListener: null, addListener: null };

    var emptyDetailHtml = panel ? panel.innerHTML : '';
    var currentDetailKey = null;
    var editingNoteId = null;

    // ------------------------------------------------------------------
    // Browser-local notes storage
    // ------------------------------------------------------------------

    var userId = page.getAttribute('data-user-id') || 'anonymous';
    var scanId = page.getAttribute('data-scan-id') || 'scan';
    var NOTES_KEY = 'cg.notes.v1.user.' + userId + '.scan.' + scanId;
    var notesByNode = Object.create(null);
    var storageAvailable = true;
    var storageWarning = '';

    function makeNoteId() {
        try {
            if (window.crypto && typeof window.crypto.randomUUID === 'function') {
                return window.crypto.randomUUID();
            }
        } catch (error) {
            /* fall through to timestamp id */
        }
        return 'note-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
    }

    function isPlainObject(value) {
        return !!value && typeof value === 'object' && !Array.isArray(value);
    }

    function loadNotes() {
        var rawValue;
        try {
            rawValue = window.localStorage.getItem(NOTES_KEY);
        } catch (error) {
            storageAvailable = false;
            storageWarning = 'Browser storage is unavailable, so notes cannot be saved in this browser.';
            return;
        }
        if (!rawValue) return;

        var parsed;
        try {
            parsed = JSON.parse(rawValue);
        } catch (error) {
            storageWarning = 'Saved browser notes were unreadable and could not be loaded.';
            return;
        }
        if (!isPlainObject(parsed)) {
            storageWarning = 'Saved browser notes were unreadable and could not be loaded.';
            return;
        }

        Object.keys(parsed).forEach(function (nodeKey) {
            var list = parsed[nodeKey];
            if (!Array.isArray(list)) return;
            var clean = [];
            list.forEach(function (item) {
                if (!item || typeof item !== 'object') return;
                var text = typeof item.text === 'string' ? item.text.slice(0, 1000) : '';
                if (!text.trim()) return;
                var createdAt = Number(item.createdAt);
                if (!isFinite(createdAt)) createdAt = Date.now();
                clean.push({
                    id: item.id != null ? String(item.id) : makeNoteId(),
                    text: text,
                    createdAt: createdAt,
                });
            });
            if (clean.length) notesByNode[String(nodeKey)] = clean;
        });
    }

    function saveNotes() {
        try {
            window.localStorage.setItem(NOTES_KEY, JSON.stringify(notesByNode));
            storageAvailable = true;
            if (storageWarning && storageWarning.indexOf('unavailable') === -1) {
                storageWarning = '';
            }
            return true;
        } catch (error) {
            storageAvailable = false;
            storageWarning = 'Browser storage is unavailable. Your changes are kept for this tab only and will be lost on reload.';
            return false;
        }
    }

    function getNotes(nodeKey) {
        return notesByNode[String(nodeKey)] || [];
    }

    function findNote(nodeKey, noteId) {
        var list = getNotes(nodeKey);
        for (var i = 0; i < list.length; i += 1) {
            if (String(list[i].id) === String(noteId)) return list[i];
        }
        return null;
    }

    loadNotes();

    function formatNoteDate(timestamp) {
        var date = new Date(timestamp);
        if (isNaN(date.getTime())) return 'Saved note';
        try {
            return date.toLocaleString(undefined, {
                month: 'short',
                day: 'numeric',
                hour: '2-digit',
                minute: '2-digit',
            });
        } catch (error) {
            return date.toLocaleString();
        }
    }

    function noteIsoDate(timestamp) {
        var date = new Date(timestamp);
        if (isNaN(date.getTime())) return '';
        try {
            return date.toISOString();
        } catch (error) {
            return '';
        }
    }

    function noteErrorEl() {
        return panel ? panel.querySelector('[data-note-error]') : null;
    }

    function setNoteError(message) {
        var el = noteErrorEl();
        if (el) el.textContent = message || '';
        var textarea = panel ? panel.querySelector('[data-note-input]') : null;
        if (textarea) {
            if (message) textarea.setAttribute('aria-invalid', 'true');
            else textarea.removeAttribute('aria-invalid');
        }
    }

    function syncStorageWarning() {
        var el = panel ? panel.querySelector('[data-note-storage-warning]') : null;
        if (el) el.textContent = storageWarning || '';
    }

    function updateNoteHint() {
        if (!panel) return;
        var textarea = panel.querySelector('[data-note-input]');
        var hint = panel.querySelector('[data-note-hint]');
        if (!textarea || !hint) return;
        hint.textContent = textarea.value.length + ' / 1000 characters';
        var submit = panel.querySelector('[data-note-submit]');
        if (submit) {
            submit.disabled = textarea.value.trim().length === 0 || textarea.value.length > 1000;
        }
    }

    function resetNoteFormState(clearText) {
        editingNoteId = null;
        if (!panel) return;
        var textarea = panel.querySelector('[data-note-input]');
        var submit = panel.querySelector('[data-note-submit]');
        var cancel = panel.querySelector('[data-note-cancel]');
        if (textarea && clearText !== false) textarea.value = '';
        if (submit) submit.textContent = 'Add note';
        if (cancel) cancel.hidden = true;
        setNoteError('');
        updateNoteHint();
    }

    function renderNotesList(nodeKey) {
        if (!panel) return;
        var listEl = panel.querySelector('[data-notes-list]');
        var countEl = panel.querySelector('[data-note-count]');
        var notes = getNotes(nodeKey);
        setText(countEl, String(notes.length));
        if (!listEl) return;

        if (!notes.length) {
            listEl.innerHTML = '<p class="notes-empty">No notes for this node yet.</p>';
            return;
        }

        listEl.innerHTML = notes.map(function (note) {
            var iso = noteIsoDate(note.createdAt);
            var timeAttr = iso ? ' datetime="' + escapeHtml(iso) + '"' : '';
            return '<article class="note-item" data-note-id="' + escapeHtml(note.id) + '">' +
                '<p class="note-text">' + escapeHtml(note.text) + '</p>' +
                '<div class="note-footer">' +
                    '<time class="note-date"' + timeAttr + '>' + escapeHtml(formatNoteDate(note.createdAt)) + '</time>' +
                    '<div class="note-actions">' +
                        '<button type="button" class="note-action" data-note-edit="' + escapeHtml(note.id) + '">Edit</button>' +
                        '<button type="button" class="note-action note-action--danger" data-note-delete="' + escapeHtml(note.id) + '">Delete</button>' +
                    '</div>' +
                '</div>' +
            '</article>';
        }).join('');
    }

    function startEditingNote(noteId) {
        if (!panel || !currentDetailKey) return;
        var note = findNote(currentDetailKey, noteId);
        if (!note) return;
        editingNoteId = String(note.id);
        var textarea = panel.querySelector('[data-note-input]');
        var submit = panel.querySelector('[data-note-submit]');
        var cancel = panel.querySelector('[data-note-cancel]');
        if (textarea) {
            textarea.value = note.text;
            textarea.focus();
            try {
                textarea.setSelectionRange(textarea.value.length, textarea.value.length);
            } catch (error) {
                /* not critical */
            }
        }
        if (submit) submit.textContent = 'Save changes';
        if (cancel) cancel.hidden = false;
        setNoteError('');
        updateNoteHint();
    }

    function cancelEditingNote() {
        resetNoteFormState(true);
        var textarea = panel ? panel.querySelector('[data-note-input]') : null;
        if (textarea) textarea.focus();
    }

    function handleNoteSubmit(event) {
        if (!panel || !currentDetailKey) return;
        event.preventDefault();

        var nodeKey = currentDetailKey;
        var textarea = panel.querySelector('[data-note-input]');
        if (!textarea) return;
        var text = textarea.value.trim();

        if (!text) {
            setNoteError('Write a note before saving.');
            textarea.focus();
            return;
        }
        if (text.length > 1000) {
            setNoteError('Notes can be up to 1,000 characters long.');
            textarea.focus();
            return;
        }

        var notes = notesByNode[nodeKey];
        if (!notes) {
            notes = [];
            notesByNode[nodeKey] = notes;
        }

        var updated = false;
        if (editingNoteId) {
            var existing = findNote(nodeKey, editingNoteId);
            if (existing) {
                existing.text = text;
                existing.updatedAt = Date.now();
                updated = true;
            }
        }
        if (!updated) {
            notes.push({ id: makeNoteId(), text: text, createdAt: Date.now() });
        }

        var saved = saveNotes();
        editingNoteId = null;
        resetNoteFormState(true);
        renderNotesList(nodeKey);
        syncStorageWarning();
        if (saved) {
            notify(updated ? 'Note updated.' : 'Note added.', 'success');
        } else {
            notify('Browser storage is unavailable. This note is kept for this tab only.', 'warning');
        }
    }

    function confirmNoteDelete(noteId) {
        if (!panel || !currentDetailKey) return;
        var nodeKey = currentDetailKey;
        var note = findNote(nodeKey, noteId);
        if (!note) return;

        var options = {
            title: 'Delete note',
            message: 'Delete this note? This cannot be undone.',
            confirmLabel: 'Delete note',
            danger: true,
        };
        var confirmFn = typeof window.cgConfirm === 'function'
            ? window.cgConfirm
            : function (settings) {
                return Promise.resolve(window.confirm((settings && settings.message) || 'Delete this note?'));
            };

        Promise.resolve(confirmFn(options)).then(function (confirmed) {
            if (!confirmed) return;
            var list = notesByNode[nodeKey];
            if (!list) return;
            var index = -1;
            for (var i = 0; i < list.length; i += 1) {
                if (String(list[i].id) === String(noteId)) {
                    index = i;
                    break;
                }
            }
            if (index === -1) return;
            list.splice(index, 1);
            if (!list.length) delete notesByNode[nodeKey];

            if (editingNoteId && String(editingNoteId) === String(noteId)) {
                editingNoteId = null;
                if (currentDetailKey === nodeKey) resetNoteFormState(true);
            }

            var saved = saveNotes();
            if (currentDetailKey === nodeKey) {
                renderNotesList(nodeKey);
                syncStorageWarning();
            }
            if (saved) {
                notify('Note deleted.', 'success');
            } else {
                notify('Browser storage is unavailable. This change is kept for this tab only.', 'warning');
            }
        });
    }

    // ------------------------------------------------------------------
    // Detail panel builders
    // ------------------------------------------------------------------

    function buildTypeBadge(node, color) {
        return '<span class="detail-type-badge" style="--node-color:' + escapeHtml(color) + '">' +
            '<span class="detail-type-dot" aria-hidden="true" style="background:' + escapeHtml(color) + '"></span>' +
            escapeHtml(node.type || 'node') +
        '</span>';
    }

    function buildFileBreadcrumb(filePath, fallbackLabel) {
        var rawPath = String(filePath || '').trim();
        if (!rawPath) {
            return '<span class="crumb-current">' + escapeHtml(fallbackLabel || 'Source') + '</span>';
        }
        var parts = rawPath.split('/').filter(function (part) { return part.length > 0; });
        if (!parts.length) {
            return '<span class="crumb-current">' + escapeHtml(rawPath) + '</span>';
        }
        return parts.map(function (part, index) {
            var isLast = index === parts.length - 1;
            return '<span' + (isLast ? ' class="crumb-current"' : '') + '>' +
                escapeHtml(part) +
            '</span>' + (isLast ? '' : '<span class="crumb-sep" aria-hidden="true">/</span>');
        }).join('');
    }

    var PY_KEYWORDS = /^(?:False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b/;

    function tokenSpan(className, text) {
        return '<span class="' + className + '">' + escapeHtml(text) + '</span>';
    }

    function highlightPythonLine(line) {
        var out = '';
        var i = 0;
        var length = line.length;

        while (i < length) {
            var ch = line.charAt(i);

            if (ch === '#') {
                out += tokenSpan('tok-comment', line.slice(i));
                break;
            }

            if (ch === '"' || ch === "'") {
                var triple = line.slice(i, i + 3) === ch + ch + ch;
                var end;
                if (triple) {
                    var tripleEnd = line.indexOf(ch + ch + ch, i + 3);
                    end = tripleEnd === -1 ? length : tripleEnd + 3;
                } else {
                    end = i + 1;
                    while (end < length) {
                        if (line.charAt(end) === '\\') {
                            end += 2;
                            continue;
                        }
                        if (line.charAt(end) === ch) {
                            end += 1;
                            break;
                        }
                        end += 1;
                    }
                }
                if (end > length) end = length;
                out += tokenSpan('tok-string', line.slice(i, end));
                i = end;
                continue;
            }

            if (ch === '@') {
                var decorator = /^@[A-Za-z_][\w.]*/.exec(line.slice(i));
                if (decorator) {
                    out += tokenSpan('tok-decorator', decorator[0]);
                    i += decorator[0].length;
                    continue;
                }
            }

            if (ch >= '0' && ch <= '9'
                && !/[A-Za-z_]/.test(line.charAt(i - 1))) {
                var number = /^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(line.slice(i));
                if (number) {
                    out += tokenSpan('tok-number', number[0]);
                    i += number[0].length;
                    continue;
                }
            }

            if (/[A-Za-z_]/.test(ch)) {
                var wordMatch = /^[A-Za-z_][A-Za-z0-9_]*/.exec(line.slice(i));
                if (wordMatch) {
                    var word = wordMatch[0];
                    var after = line.slice(i + word.length);
                    if (PY_KEYWORDS.test(word)) {
                        out += tokenSpan('tok-keyword', word);
                    } else if (/^\s*\(/.test(after)) {
                        out += tokenSpan('tok-function', word);
                    } else {
                        out += escapeHtml(word);
                    }
                    i += word.length;
                    continue;
                }
            }

            out += escapeHtml(ch);
            i += 1;
        }

        return out;
    }

    function buildCodeSection(node) {
        var startLine = Number(node.lineno);
        if (!isFinite(startLine) || startLine < 1) startLine = 1;
        startLine = Math.floor(startLine);

        var filePath = typeof node.file === 'string' ? node.file : '';
        var source = typeof node.source === 'string' ? node.source : '';
        var head = '<div class="code-viewer-head">' +
            '<div class="code-breadcrumb">' + buildFileBreadcrumb(filePath, node.label) + '</div>' +
            '<span class="code-meta">' + (source ? 'Starts at line ' + startLine : 'No snippet') + '</span>' +
        '</div>';

        var body;
        if (source) {
            var lines = source.replace(/\r\n?/g, '\n').split('\n');
            if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop();
            var linesHtml = lines.map(function (line, index) {
                var selectedClass = index === 0 ? ' is-selected-line' : '';
                return '<div class="code-line' + selectedClass + '">' +
                    '<span class="line-no" aria-hidden="true">' + (startLine + index) + '</span>' +
                    '<code class="line-code">' + highlightPythonLine(line) + '</code>' +
                '</div>';
            }).join('');
            body = '<div class="code-scroll" tabindex="0" role="region" aria-label="Source snippet for ' +
                    escapeHtml(String(node.label == null ? node.id : node.label)) + '">' +
                    '<div class="code-lines">' + linesHtml + '</div>' +
                '</div>';
        } else {
            var emptyTitle = node.type === 'file'
                ? 'No source snippet for file nodes'
                : 'No source snippet stored';
            var emptyMessage;
            if (node.type === 'file') {
                emptyMessage = 'This node represents the file ' +
                    (filePath ? '<code>' + escapeHtml(filePath) + '</code>' : 'path') +
                    '. File nodes are structural references only — open a class, function or method node to inspect its stored AST segment.';
            } else {
                emptyMessage = 'No AST source segment was stored for this node. Open its file node or a related node to see nearby source.';
            }
            body = '<div class="code-empty">' +
                '<strong>' + escapeHtml(emptyTitle) + '</strong>' +
                '<span>' + emptyMessage + '</span>' +
            '</div>';
        }

        return '<section class="detail-section" aria-label="Source code">' +
            '<div class="detail-section-head"><h3>Source</h3><span class="detail-count">' +
                (source ? 'Snippet' : 'Empty') +
            '</span></div>' +
            '<div class="code-viewer">' + head + body + '</div>' +
            '<p class="code-caption">' +
                (source
                    ? 'Shows the AST source segment stored for this node — not the full file. Line numbers begin at the node’s stored line.'
                    : 'CodeGraph stores AST source segments for some node types only; complete repository files are never kept.') +
            '</p>' +
        '</section>';
    }

    function buildRelationshipSection(title, directionLabel, items) {
        var list = Array.isArray(items) ? items : [];
        var head = '<div class="detail-section-head">' +
            '<h3>' + escapeHtml(title) + '</h3>' +
            '<span class="detail-count">' + list.length + '</span>' +
        '</div>';

        if (!list.length) {
            return '<section class="detail-section" aria-label="' + escapeHtml(title) + '">' +
                head +
                '<p class="rel-empty">No ' + escapeHtml(directionLabel) + ' references found for this node.</p>' +
            '</section>';
        }

        var shown = list.slice(0, 60);
        var rows = shown.map(function (item) {
            var targetId = item && item.id !== undefined && item.id !== null ? String(item.id) : '';
        var targetNode = targetId ? nodesById[targetId] : null;
        var rawLabel = item && item.label !== undefined && item.label !== null
            ? item.label
            : (targetNode && targetNode.label != null ? targetNode.label : (targetId || 'Unknown'));
        if (!targetNode) {
            return '<li><div class="rel-empty">' + escapeHtml(rawLabel) + ' — not present in this graph</div></li>';
        }
        var typeText = item && item.type ? String(item.type) : 'relation';
        var typeClass = typeText.replace(/[^a-z0-9_-]/gi, '').toLowerCase() || 'relation';
        var targetFile = typeof targetNode.file === 'string' ? targetNode.file.trim() : '';
        var targetLine = targetNode.lineno !== undefined && targetNode.lineno !== null && targetNode.lineno !== ''
            ? String(targetNode.lineno)
            : '';
        var pathText = targetFile
            ? (targetLine ? targetFile + ':' + targetLine : targetFile)
            : 'File path not stored';
        return '<li>' +
            '<button type="button" class="rel-item" data-goto="' + escapeHtml(targetId) + '"' +
                    ' title="Open details for ' + escapeHtml(rawLabel) + '">' +
                '<span class="rel-main">' +
                    '<span class="rel-label">' + escapeHtml(rawLabel) + '</span>' +
                    '<span class="rel-path">' + escapeHtml(pathText) + '</span>' +
                '</span>' +
                '<span class="rel-side">' +
                    '<span class="rel-type rel-type--' + escapeHtml(typeClass) + '">' + escapeHtml(typeText) + '</span>' +
                    '<svg class="rel-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>' +
                '</span>' +
            '</button>' +
        '</li>';
    }).join('');

        var more = '';
        if (list.length > shown.length) {
            more = '<li><div class="rel-empty">+ ' + (list.length - shown.length) + ' more not shown.</div></li>';
        }

        return '<section class="detail-section" aria-label="' + escapeHtml(title) + '">' +
            head +
            '<ul class="rel-list">' + rows + more + '</ul>' +
        '</section>';
    }

    function buildNotesSection(nodeKey) {
        return '<section class="detail-section" aria-label="Notes">' +
            '<div class="detail-section-head">' +
                '<h3>Notes</h3>' +
                '<span class="detail-count" data-note-count>' + getNotes(nodeKey).length + '</span>' +
            '</div>' +
            '<p class="notes-caption">Browser-local only — saved in this browser for this scan. Notes are not uploaded, shared or synced across devices.</p>' +
            '<p class="field-error" data-note-storage-warning role="status">' + escapeHtml(storageWarning) + '</p>' +
            '<form class="note-form" data-note-form novalidate>' +
                '<label class="sr-only" for="note-input">Add a note for this node</label>' +
                '<textarea id="note-input" class="textarea note-input" data-note-input rows="3" maxlength="1000" placeholder="Add a note for this node…"></textarea>' +
                '<p class="field-error" data-note-error role="alert"></p>' +
                '<div class="note-form-actions">' +
                    '<span class="note-hint" data-note-hint>0 / 1000 characters</span>' +
                    '<button type="submit" class="btn btn-secondary" data-note-submit disabled>Add note</button>' +
                    '<button type="button" class="btn btn-ghost" data-note-cancel hidden>Cancel</button>' +
                '</div>' +
            '</form>' +
            '<div class="notes-list" data-notes-list></div>' +
        '</section>';
    }

    function buildDetailHtml(node) {
        var color = TYPE_COLOR[node.type] || '#666661';
        var incoming = Array.isArray(node.incoming) ? node.incoming : [];
        var outgoing = Array.isArray(node.outgoing) ? node.outgoing : [];

        var flags = '';
        if (node.dead) flags += '<span class="badge badge-warning flag-dead">Dead-code candidate</span>';
        if (node.in_cycle) flags += '<span class="badge badge-danger flag-cycle">In circular import</span>';

        var filePath = node.file ? escapeHtml(node.file) : 'No file path stored';
        var hasLine = node.lineno !== undefined && node.lineno !== null && node.lineno !== '';
        var sourceLine = hasLine ? 'Line ' + escapeHtml(node.lineno) : 'Not available';
        var lineChip = hasLine ? 'Line ' + escapeHtml(node.lineno) : 'No line';
        var incomingLabel = incoming.length === 1 ? 'reference' : 'references';
        var outgoingLabel = outgoing.length === 1 ? 'reference' : 'references';

        return '<header class="detail-top">' +
                '<div class="detail-type-row">' +
                    buildTypeBadge(node, color) +
                    '<div class="detail-head-actions">' +
                        '<div class="detail-flags">' + flags + '</div>' +
                        '<button type="button" class="detail-close" data-detail-close' +
                                ' aria-label="Close node details" title="Close details">' +
                            '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>' +
                        '</button>' +
                    '</div>' +
                '</div>' +
                '<h2 class="detail-title" tabindex="-1">' +
                    escapeHtml(node.label == null ? node.id : node.label) +
                '</h2>' +
                '<div class="detail-location">' +
                    '<p class="detail-file-path">' +
                        '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h3l2 2h6A2.5 2.5 0 0 1 20 9.5v7A2.5 2.5 0 0 1 17.5 19h-11A2.5 2.5 0 0 1 4 16.5z"/></svg>' +
                        '<span>' + filePath + '</span>' +
                    '</p>' +
                    '<span class="detail-line-chip">' + lineChip + '</span>' +
                '</div>' +
            '</header>' +
            '<dl class="detail-meta">' +
                '<div class="detail-meta-item detail-meta-item--stat">' +
                    '<dt class="detail-meta-label">Incoming</dt>' +
                    '<dd class="detail-meta-value">' +
                        '<strong class="detail-stat-num">' + incoming.length + '</strong>' +
                        '<span class="detail-stat-unit">' + incomingLabel + '</span>' +
                    '</dd>' +
                '</div>' +
                '<div class="detail-meta-item detail-meta-item--stat">' +
                    '<dt class="detail-meta-label">Outgoing</dt>' +
                    '<dd class="detail-meta-value">' +
                        '<strong class="detail-stat-num">' + outgoing.length + '</strong>' +
                        '<span class="detail-stat-unit">' + outgoingLabel + '</span>' +
                    '</dd>' +
                '</div>' +
                '<div class="detail-meta-item">' +
                    '<dt class="detail-meta-label">Type</dt>' +
                    '<dd class="detail-meta-value">' + escapeHtml(node.type || 'unknown') + '</dd>' +
                '</div>' +
                '<div class="detail-meta-item">' +
                    '<dt class="detail-meta-label">Source line</dt>' +
                    '<dd class="detail-meta-value">' + sourceLine + '</dd>' +
                '</div>' +
                '<div class="detail-meta-item detail-meta-item--wide">' +
                    '<dt class="detail-meta-label">Node ID</dt>' +
                    '<dd class="detail-meta-value detail-meta-value--mono">' + escapeHtml(node.id) + '</dd>' +
                '</div>' +
            '</dl>' +
            buildCodeSection(node) +
            buildRelationshipSection('Incoming references', 'incoming', incoming) +
            buildRelationshipSection('Outgoing references', 'outgoing', outgoing) +
            buildNotesSection(String(node.id));
    }

    // ------------------------------------------------------------------
    // Details panel open/close state (desktop collapse, mobile slide-over)
    // ------------------------------------------------------------------

    function detailIsDrawer() {
        return !!(detailDrawerQuery && detailDrawerQuery.matches);
    }

    function isDetailOpen() {
        if (!bodyEl) return false;
        if (detailIsDrawer()) return bodyEl.classList.contains('detail-open');
        return !bodyEl.classList.contains('detail-hidden');
    }

    function syncDetailToggle() {
        if (detailToggle) {
            detailToggle.setAttribute('aria-expanded', String(isDetailOpen()));
        }
        if (panel) {
            var hiddenFromAT = !isDetailOpen() && (detailIsDrawer() || bodyEl.classList.contains('detail-hidden'));
            panel.setAttribute('aria-hidden', String(hiddenFromAT));
        }
    }

    function setDetailOpen(isOpen) {
        if (!bodyEl || !panel) return;
        if (detailIsDrawer()) {
            bodyEl.classList.remove('detail-hidden');
            bodyEl.classList.toggle('detail-open', !!isOpen);
        } else {
            bodyEl.classList.remove('detail-open');
            bodyEl.classList.toggle('detail-hidden', !isOpen);
        }
        syncDetailToggle();
    }

    function focusDetailHead() {
        if (!panel) return;
        var target = panel.querySelector('.detail-title') || panel.querySelector('[data-detail-close]');
        if (!target || typeof target.focus !== 'function') return;
        try {
            target.focus({ preventScroll: true });
        } catch (error) {
            target.focus();
        }
    }

    function closeDetailPanel(restoreFocus) {
        setDetailOpen(false);
        if (restoreFocus && detailToggle && typeof detailToggle.focus === 'function') {
            detailToggle.focus();
        }
    }

    function renderDetail(nodeId, options) {
        if (!panel) return;
        var node = nodesById[String(nodeId)];
        if (!node) return;
        options = options || {};

        var drawerWasOpen = detailIsDrawer() && bodyEl && bodyEl.classList.contains('detail-open');
        currentDetailKey = String(node.id);
        editingNoteId = null;
        panel.innerHTML = buildDetailHtml(node);
        renderNotesList(currentDetailKey);
        syncStorageWarning();
        resetNoteFormState(false);
        setDetailOpen(true);
        panel.scrollTop = 0;

        panel.classList.remove('detail-enter');
        if (!reducedMotion()) {
            // Restart the subtle section transition for the newly selected node.
            void panel.offsetWidth;
        }
        panel.classList.add('detail-enter');

        var scroller = panel.querySelector('.code-scroll');
        if (scroller) scroller.scrollLeft = 0;

        if (options.focusDetail || (detailIsDrawer() && !drawerWasOpen)) {
            focusDetailHead();
        }
    }

    function showEmptyDetail() {
        if (!panel) return;
        currentDetailKey = null;
        editingNoteId = null;
        panel.innerHTML = emptyDetailHtml;
        panel.classList.remove('detail-enter');
        if (detailIsDrawer() && bodyEl && bodyEl.classList.contains('detail-open')) {
            setDetailOpen(false);
        }
    }

    // ------------------------------------------------------------------
    // Filter summaries and visibility
    // ------------------------------------------------------------------

    function initLegendCounts() {
        var typeCounts = Object.create(null);
        var edgeCounts = Object.create(null);
        rawNodes.forEach(function (node) {
            var type = String(node.type || 'unknown');
            typeCounts[type] = (typeCounts[type] || 0) + 1;
        });
        rawEdges.forEach(function (edge) {
            var type = String(edge.type || 'unknown');
            edgeCounts[type] = (edgeCounts[type] || 0) + 1;
        });
        Array.prototype.forEach.call(document.querySelectorAll('[data-type-count]'), function (el) {
            setText(el, typeCounts[el.getAttribute('data-type-count')] || 0);
        });
        Array.prototype.forEach.call(document.querySelectorAll('[data-edge-count]'), function (el) {
            setText(el, edgeCounts[el.getAttribute('data-edge-count')] || 0);
        });
    }

    function checkedValues(toggles) {
        var active = Object.create(null);
        toggles.forEach(function (toggle) {
            if (toggle.checked) active[toggle.value] = true;
        });
        return active;
    }

    function applyTypeFilters() {
        var active = checkedValues(typeToggles);
        var hasToggles = typeToggles.length > 0;
        var visible = 0;
        var updates = rawNodes.map(function (node) {
            var show = !hasToggles || !!active[String(node.type || '')];
            if (show) visible += 1;
            return { id: node.id, hidden: !show };
        });
        visNodes.update(updates);
        setText(typeSummary, visible + ' of ' + rawNodes.length + ' nodes');
    }

    function applyEdgeFilters() {
        var active = checkedValues(edgeToggles);
        var hasToggles = edgeToggles.length > 0;
        var visible = 0;
        var updates = rawEdges.map(function (edge, index) {
            var show = !hasToggles || !!active[String(edge.type || '')];
            if (show) visible += 1;
            return { id: 'e' + index, hidden: !show };
        });
        visEdges.update(updates);
        setText(edgeSummary, visible + ' of ' + rawEdges.length + ' edges');
    }

    function isNodeTypeVisible(node) {
        if (!typeToggles.length) return true;
        for (var i = 0; i < typeToggles.length; i += 1) {
            if (typeToggles[i].value === node.type) return typeToggles[i].checked;
        }
        return false;
    }

    function ensureNodeTypesVisible(keys) {
        var changed = false;
        keys.forEach(function (key) {
            var node = nodesById[String(key)];
            if (!node) return;
            for (var i = 0; i < typeToggles.length; i += 1) {
                if (typeToggles[i].value === node.type && !typeToggles[i].checked) {
                    typeToggles[i].checked = true;
                    changed = true;
                }
            }
        });
        if (changed) applyTypeFilters();
    }

    // ------------------------------------------------------------------
    // Search
    // ------------------------------------------------------------------

    var searchMatches = [];

    function updateSearch() {
        if (!searchInput) return;
        var rawQuery = searchInput.value || '';
        var query = rawQuery.trim().toLowerCase();
        if (searchClear) searchClear.hidden = query.length === 0;

        if (!query) {
            searchMatches = [];
            visNodes.update(rawNodes.map(function (node) {
                return { id: node.id, font: cloneFont(BASE_FONT) };
            }));
            setText(searchSummary, '');
            return;
        }

        searchMatches = rawNodes.filter(function (node) {
            return String(node.label == null ? node.id : node.label).toLowerCase().indexOf(query) !== -1;
        }).map(function (node) {
            return String(node.id);
        });

        visNodes.update(rawNodes.map(function (node) {
            var label = String(node.label == null ? node.id : node.label).toLowerCase();
            var match = label.indexOf(query) !== -1;
            return { id: node.id, font: cloneFont(match ? MATCH_FONT : DIM_FONT) };
        }));

        if (searchMatches.length) {
            setText(
                searchSummary,
                'Found ' + searchMatches.length + ' matching node' + (searchMatches.length === 1 ? '' : 's') + '.'
            );
            var visibleKeys = searchMatches.filter(function (key) {
                var node = nodesById[key];
                return node && isNodeTypeVisible(node);
            });
            var keysToFit = visibleKeys.length ? visibleKeys : searchMatches;
            fitView({
                nodes: keysToFit.map(function (key) { return nodesById[key].id; }),
                animation: animOptions({ duration: 400 }),
                maxZoomLevel: 2.2,
            });
        } else {
            setText(searchSummary, 'No nodes match “' + rawQuery.trim() + '”.');
        }
    }

    // ------------------------------------------------------------------
    // Zoom, fit, export
    // ------------------------------------------------------------------

    function updateZoomLevel(scale) {
        if (!zoomLevelEl) return;
        var value = typeof scale === 'number'
            ? scale
            : (network && typeof network.getScale === 'function' ? network.getScale() : 1);
        if (!isFinite(value) || value <= 0) value = 1;
        zoomLevelEl.textContent = Math.round(value * 100) + '%';
    }

    var graphFrozen = false;
    var layoutShaped = false;

    // The force layout is roughly isotropic, while the desktop canvas is tall.
    // Stretch the settled layout vertically so it uses the full canvas height
    // (and the width-based fit scale can stay large without bunching labels).
    function shapeLayoutForCanvas() {
        if (layoutShaped || !network) return;
        layoutShaped = true;
        var rect = container.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        var ids = rawNodes.map(function (node) { return node.id; });
        var positions;
        try {
            positions = network.getPositions(ids);
        } catch (error) {
            return;
        }
        if (!positions) return;
        var minX = Infinity;
        var maxX = -Infinity;
        var minY = Infinity;
        var maxY = -Infinity;
        ids.forEach(function (id) {
            var point = positions[id];
            if (!point || !isFinite(point.x) || !isFinite(point.y)) return;
            if (point.x < minX) minX = point.x;
            if (point.x > maxX) maxX = point.x;
            if (point.y < minY) minY = point.y;
            if (point.y > maxY) maxY = point.y;
        });
        var rangeX = maxX - minX;
        var rangeY = maxY - minY;
        if (!isFinite(rangeX) || !isFinite(rangeY) || rangeX <= 0 || rangeY <= 0) return;
        var targetAspect = rect.width / rect.height;
        if (!isFinite(targetAspect) || targetAspect <= 0) return;
        // Label-based shapes add horizontal width; account for it so the settled
        // graph fills the canvas in both directions while keeping comfortable space.
        var estimatedWidth = rangeX + 105;
        var estimatedHeight = rangeY + 30;
        var desiredHeight = estimatedWidth / targetAspect;
        var factor = Math.min(2.8, Math.max(1, (desiredHeight - 30) / Math.max(rangeY, estimatedHeight - 30)));
        if (factor < 1.05) return;
        var centerY = (minY + maxY) / 2;
        ids.forEach(function (id) {
            var point = positions[id];
            if (!point) return;
            network.moveNode(id, point.x, centerY + (point.y - centerY) * factor);
        });
    }

    function fitView(options) {
        if (!network) return;
        options = options || {};
        var animation = options.animation;
        if (animation === undefined) animation = animOptions({ duration: 400 });
        var fitOptions = {
            animation: animation,
            minZoomLevel: typeof options.minZoomLevel === 'number' ? options.minZoomLevel : FIT_MIN_ZOOM,
            maxZoomLevel: typeof options.maxZoomLevel === 'number' ? options.maxZoomLevel : FIT_MAX_ZOOM,
        };
        if (options.nodes && options.nodes.length) fitOptions.nodes = options.nodes;
        try {
            network.fit(fitOptions);
        } catch (error) {
            console.error('CodeGraph: could not fit graph view', error);
        }
        updateZoomLevel();
        if (animation) {
            var syncDelay = typeof animation === 'object' && animation.duration
                ? animation.duration + 60
                : 460;
            window.setTimeout(function () { updateZoomLevel(); }, syncDelay);
        }
    }

    function freezeAndFit() {
        if (graphFrozen || !network) return;
        graphFrozen = true;
        try {
            if (typeof network.stopSimulation === 'function') network.stopSimulation();
            network.setOptions({ physics: false });
        } catch (error) {
            console.error('CodeGraph: could not freeze graph layout', error);
        }
        shapeLayoutForCanvas();
        fitView({ animation: false });
        if (typeof window.requestAnimationFrame === 'function') {
            window.requestAnimationFrame(function () {
                if (graphFrozen) fitView({ animation: false });
            });
        }
    }

    var refitTimer = null;

    function scheduleRefit() {
        if (!graphFrozen || !network) return;
        if (refitTimer) window.clearTimeout(refitTimer);
        refitTimer = window.setTimeout(function () {
            refitTimer = null;
            if (graphFrozen && network) fitView({ animation: false });
        }, 140);
    }

    function zoomBy(factor) {
        if (!network) return;
        var current = network.getScale();
        if (!isFinite(current) || current <= 0) current = 1;
        var next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, current * factor));
        network.moveTo({
            scale: next,
            position: network.getViewPosition(),
            animation: animOptions({ duration: 120 }),
        });
        updateZoomLevel(next);
    }

    function fitGraph() {
        if (!network) return;
        fitView();
    }

    function exportPng() {
        var canvases = container.querySelectorAll('canvas');
        if (!canvases.length) {
            notify('The graph is not ready to export yet.', 'warning');
            return;
        }
        var primary = canvases[0];
        var width = primary.width || container.clientWidth;
        var height = primary.height || container.clientHeight;
        if (!width || !height) {
            notify('The graph is not ready to export yet.', 'warning');
            return;
        }

        var output = document.createElement('canvas');
        output.width = width;
        output.height = height;
        var ctx = output.getContext('2d');
        if (!ctx) {
            notify('Could not export the graph image.', 'error');
            return;
        }

        // Composite the transparent vis canvas over the paper dot-grid background.
        ctx.fillStyle = '#F7F7F5';
        ctx.fillRect(0, 0, width, height);

        var clientWidth = container.clientWidth || width;
        var ratio = width / clientWidth;
        if (!isFinite(ratio) || ratio <= 0) ratio = 1;
        var spacing = 22 * ratio;
        if (spacing >= 6) {
            ctx.fillStyle = 'rgba(9, 9, 9, 0.12)';
            var radius = Math.max(1 * ratio, 1);
            for (var x = spacing / 2; x < width; x += spacing) {
                for (var y = spacing / 2; y < height; y += spacing) {
                    ctx.beginPath();
                    ctx.arc(x, y, radius, 0, Math.PI * 2, false);
                    ctx.fill();
                }
            }
        }

        Array.prototype.forEach.call(canvases, function (canvas) {
            if (!canvas.width || !canvas.height) return;
            try {
                ctx.drawImage(canvas, 0, 0, canvas.width, canvas.height, 0, 0, width, height);
            } catch (error) {
                console.error('CodeGraph: could not copy graph canvas to export', error);
            }
        });

        var scanName = page.getAttribute('data-scan-name') || 'graph';
        var safeName = scanName.toLowerCase()
            .replace(/[^a-z0-9]+/g, '-')
            .replace(/^-+|-+$/g, '')
            .slice(0, 60) || 'graph';
        var filename = 'codegraph-' + safeName + '.png';

        function download(url, revoke) {
            var link = document.createElement('a');
            link.href = url;
            link.download = filename;
            link.style.display = 'none';
            document.body.appendChild(link);
            try {
                link.click();
            } catch (error) {
                console.error('CodeGraph: export download failed', error);
            }
            document.body.removeChild(link);
            if (revoke) {
                window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
            }
        }

        if (typeof output.toBlob === 'function') {
            output.toBlob(function (blob) {
                if (!blob) {
                    notify('Could not export the graph image.', 'error');
                    return;
                }
                download(URL.createObjectURL(blob), true);
                notify('Graph exported as PNG.', 'success');
            }, 'image/png');
        } else {
            try {
                download(output.toDataURL('image/png'), false);
                notify('Graph exported as PNG.', 'success');
            } catch (error) {
                console.error('CodeGraph: export failed', error);
                notify('Could not export the graph image.', 'error');
            }
        }
    }

    // ------------------------------------------------------------------
    // Navigation, highlighting, reset
    // ------------------------------------------------------------------

    function closeFiltersPanel() {
        if (!bodyEl) return;
        bodyEl.classList.remove('filters-open');
        if (filtersToggle) filtersToggle.setAttribute('aria-expanded', 'false');
    }

    function navigateToNode(nodeId, focusDetail) {
        if (!network) return;
        var node = nodesById[String(nodeId)];
        if (!node) return;
        ensureNodeTypesVisible([String(node.id)]);
        closeContextMenu(false);
        closeFiltersPanel();
        try {
            network.selectNodes([node.id]);
            network.focus(node.id, {
                scale: Math.max(network.getScale() || 1, 1.1),
                animation: animOptions({ duration: 400 }),
            });
        } catch (error) {
            console.error('CodeGraph: could not focus node', error);
        }
        renderDetail(node.id, { focusDetail: !!focusDetail });
    }

    function focusNode(nodeId) {
        if (!network) return;
        var node = nodesById[String(nodeId)];
        if (!node) return;
        ensureNodeTypesVisible([String(node.id)]);
        closeFiltersPanel();
        try {
            network.selectNodes([node.id]);
            network.focus(node.id, {
                scale: Math.max(network.getScale() || 1, 1.25),
                animation: animOptions({ duration: 400 }),
            });
        } catch (error) {
            console.error('CodeGraph: could not focus node', error);
        }
    }

    function highlightNodes(kind) {
        if (!network) return;
        var matches;
        var noun;
        var emptyMessage;
        if (kind === 'dead') {
            matches = rawNodes.filter(function (node) { return !!node.dead; });
            noun = 'dead-code candidate';
            emptyMessage = 'No dead-code candidates found in this scan.';
        } else {
            matches = rawNodes.filter(function (node) { return !!node.in_cycle; });
            noun = 'circular import node';
            emptyMessage = 'No circular imports found in this scan.';
        }

        if (!matches.length) {
            notify(emptyMessage, 'info');
            return;
        }

        var keys = matches.map(function (node) { return String(node.id); });
        ensureNodeTypesVisible(keys);
        var ids = matches.map(function (node) { return node.id; });
        try {
            network.selectNodes(ids);
        } catch (error) {
            console.error('CodeGraph: could not highlight nodes', error);
            return;
        }
        fitView({ nodes: ids, animation: animOptions({ duration: 450 }), maxZoomLevel: 2.2 });
        closeFiltersPanel();
        notify('Highlighted ' + matches.length + ' ' + noun + (matches.length === 1 ? '' : 's') + '.', 'info');
    }

    function resetGraph() {
        if (network) {
            try {
                network.unselectAll();
                fitView({ animation: animOptions({ duration: 400 }) });
            } catch (error) {
                console.error('CodeGraph: could not reset graph view', error);
            }
        }
        if (searchInput) searchInput.value = '';
        if (searchClear) searchClear.hidden = true;
        updateSearch();
        typeToggles.forEach(function (toggle) { toggle.checked = true; });
        edgeToggles.forEach(function (toggle) { toggle.checked = toggle.value !== 'contains'; });
        applyTypeFilters();
        applyEdgeFilters();
        showEmptyDetail();
        closeContextMenu(false);
        closeFiltersPanel();
        updateZoomLevel();
    }

    // ------------------------------------------------------------------
    // Context menu
    // ------------------------------------------------------------------

    var contextNodeKey = null;
    var contextReturnFocus = null;

    function openContextMenu(nodeKey, clientX, clientY) {
        if (!contextMenu) return;
        var node = nodesById[String(nodeKey)];
        if (!node) return;

        contextNodeKey = String(node.id);
        contextReturnFocus = document.activeElement;
        contextMenu.hidden = false;
        contextMenu.style.left = '0px';
        contextMenu.style.top = '0px';

        var rect = contextMenu.getBoundingClientRect();
        var viewportWidth = window.innerWidth || document.documentElement.clientWidth || 1024;
        var viewportHeight = window.innerHeight || document.documentElement.clientHeight || 768;
        var left = Math.max(8, Math.min(clientX, viewportWidth - rect.width - 8));
        var top = Math.max(8, Math.min(clientY, viewportHeight - rect.height - 8));
        contextMenu.style.left = left + 'px';
        contextMenu.style.top = top + 'px';

        var firstItem = contextMenu.querySelector('.graph-context-item');
        if (firstItem) firstItem.focus();
    }

    function closeContextMenu(restoreFocus) {
        if (!contextMenu || contextMenu.hidden) {
            contextNodeKey = null;
            contextReturnFocus = null;
            return;
        }
        contextMenu.hidden = true;
        contextNodeKey = null;
        if (restoreFocus && contextReturnFocus
            && document.contains(contextReturnFocus)
            && typeof contextReturnFocus.focus === 'function') {
            contextReturnFocus.focus();
        }
        contextReturnFocus = null;
    }

    function fallbackCopyText(text) {
        var helper = document.createElement('textarea');
        helper.value = text;
        helper.setAttribute('readonly', 'readonly');
        helper.style.position = 'fixed';
        helper.style.top = '-1000px';
        helper.style.opacity = '0';
        document.body.appendChild(helper);
        helper.select();
        var ok = false;
        try {
            ok = document.execCommand('copy');
        } catch (error) {
            ok = false;
        }
        document.body.removeChild(helper);
        return ok;
    }

    function copyNodeId(node) {
        var text = String(node.id);
        function report(ok) {
            if (ok) notify('Node ID copied to clipboard.', 'success');
            else notify('Could not copy the node ID. You can select it from the details panel instead.', 'error');
        }
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
            navigator.clipboard.writeText(text).then(function () {
                report(true);
            }, function () {
                report(fallbackCopyText(text));
            });
            return;
        }
        report(fallbackCopyText(text));
    }

    // ------------------------------------------------------------------
    // Offcanvas filters
    // ------------------------------------------------------------------

    var filtersReturnFocus = null;

    function filtersAreOffcanvas() {
        if (window.matchMedia) return window.matchMedia('(max-width: 1179px)').matches;
        return window.innerWidth <= 1179;
    }

    function openFiltersPanel() {
        if (!bodyEl) return;
        // Only the toolbar toggle opens the drawer, so it is always the element
        // that should receive focus back when the drawer closes.
        filtersReturnFocus = filtersToggle || document.activeElement;
        bodyEl.classList.add('filters-open');
        if (filtersToggle) filtersToggle.setAttribute('aria-expanded', 'true');
        if (filtersClose && filtersAreOffcanvas()) {
            filtersClose.focus();
        }
    }

    function closeFiltersWithFocus() {
        if (!bodyEl || !bodyEl.classList.contains('filters-open')) return;
        closeFiltersPanel();
        if (filtersReturnFocus && document.contains(filtersReturnFocus)
            && typeof filtersReturnFocus.focus === 'function') {
            filtersReturnFocus.focus();
        } else if (filtersToggle && typeof filtersToggle.focus === 'function') {
            filtersToggle.focus();
        }
        filtersReturnFocus = null;
    }

    // ------------------------------------------------------------------
    // Event wiring
    // ------------------------------------------------------------------

    if (panel) {
        panel.addEventListener('click', function (event) {
            var closeBtn = closestWithin(event.target, '[data-detail-close]', panel);
            if (closeBtn) {
                event.preventDefault();
                closeDetailPanel(true);
                return;
            }
            var gotoBtn = closestWithin(event.target, '[data-goto]', panel);
            if (gotoBtn) {
                event.preventDefault();
                navigateToNode(gotoBtn.getAttribute('data-goto'), true);
                return;
            }
            var editBtn = closestWithin(event.target, '[data-note-edit]', panel);
            if (editBtn) {
                startEditingNote(editBtn.getAttribute('data-note-edit'));
                return;
            }
            var deleteBtn = closestWithin(event.target, '[data-note-delete]', panel);
            if (deleteBtn) {
                confirmNoteDelete(deleteBtn.getAttribute('data-note-delete'));
                return;
            }
            var cancelBtn = closestWithin(event.target, '[data-note-cancel]', panel);
            if (cancelBtn) {
                cancelEditingNote();
            }
        });

        panel.addEventListener('submit', function (event) {
            var form = event.target;
            if (form && typeof form.matches === 'function' && form.matches('[data-note-form]')) {
                handleNoteSubmit(event);
            }
        });

        panel.addEventListener('input', function (event) {
            var target = event.target;
            if (target && typeof target.matches === 'function' && target.matches('[data-note-input]')) {
                updateNoteHint();
                if (noteErrorEl() && noteErrorEl().textContent) setNoteError('');
            }
        });
    }

    if (detailToggle) {
        detailToggle.addEventListener('click', function () {
            if (isDetailOpen()) {
                setDetailOpen(false);
                return;
            }
            setDetailOpen(true);
            if (detailIsDrawer() && panel) {
                var detailCloseBtn = panel.querySelector('[data-detail-close]');
                if (detailCloseBtn && typeof detailCloseBtn.focus === 'function') {
                    detailCloseBtn.focus();
                }
            }
        });
    }

    if (detailBackdrop) {
        detailBackdrop.addEventListener('click', function () {
            closeDetailPanel(true);
        });
    }

    function handleDetailViewportChange(event) {
        if (!bodyEl) return;
        if (event.matches) {
            // Entering drawer mode: start closed; selecting a node opens it.
            bodyEl.classList.remove('detail-hidden');
            bodyEl.classList.remove('detail-open');
        } else {
            // Back on desktop the third column is visible again by default.
            bodyEl.classList.remove('detail-open');
            bodyEl.classList.remove('detail-hidden');
        }
        syncDetailToggle();
    }

    if (detailDrawerQuery && typeof detailDrawerQuery.addEventListener === 'function') {
        detailDrawerQuery.addEventListener('change', handleDetailViewportChange);
    } else if (detailDrawerQuery && typeof detailDrawerQuery.addListener === 'function') {
        detailDrawerQuery.addListener(handleDetailViewportChange);
    }

    // Normalize initial detail state for the current viewport.
    if (bodyEl) {
        bodyEl.classList.remove('detail-open');
        bodyEl.classList.remove('detail-hidden');
        syncDetailToggle();
    }

    if (searchInput) {
        searchInput.addEventListener('input', updateSearch);
        searchInput.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && searchInput.value) {
                event.preventDefault();
                event.stopPropagation();
                searchInput.value = '';
                updateSearch();
            }
        });
    }
    if (searchClear) {
        searchClear.addEventListener('click', function () {
            if (!searchInput) return;
            searchInput.value = '';
            updateSearch();
            searchInput.focus();
        });
    }

    typeToggles.forEach(function (toggle) {
        toggle.addEventListener('change', applyTypeFilters);
    });
    edgeToggles.forEach(function (toggle) {
        toggle.addEventListener('change', applyEdgeFilters);
    });

    Array.prototype.forEach.call(document.querySelectorAll('[data-graph-highlight]'), function (button) {
        button.addEventListener('click', function () {
            highlightNodes(button.getAttribute('data-graph-highlight'));
        });
    });

    var highlightDeadBtn = document.getElementById('btn-highlight-dead');
    if (highlightDeadBtn) {
        highlightDeadBtn.addEventListener('click', function () { highlightNodes('dead'); });
    }
    var highlightCyclesBtn = document.getElementById('btn-highlight-cycles');
    if (highlightCyclesBtn) {
        highlightCyclesBtn.addEventListener('click', function () { highlightNodes('cycles'); });
    }

    var zoomInBtn = document.getElementById('btn-zoom-in');
    if (zoomInBtn) zoomInBtn.addEventListener('click', function () { zoomBy(1.2); });
    var zoomOutBtn = document.getElementById('btn-zoom-out');
    if (zoomOutBtn) zoomOutBtn.addEventListener('click', function () { zoomBy(1 / 1.2); });
    var fitBtn = document.getElementById('btn-fit');
    if (fitBtn) fitBtn.addEventListener('click', fitGraph);
    var exportBtn = document.getElementById('btn-export');
    if (exportBtn) exportBtn.addEventListener('click', exportPng);
    var resetBtn = document.getElementById('btn-reset');
    if (resetBtn) resetBtn.addEventListener('click', resetGraph);

    if (filtersToggle) {
        filtersToggle.addEventListener('click', function () {
            if (bodyEl && bodyEl.classList.contains('filters-open')) closeFiltersWithFocus();
            else openFiltersPanel();
        });
    }
    if (filtersClose) {
        filtersClose.addEventListener('click', closeFiltersWithFocus);
    }
    if (filtersBackdrop) {
        filtersBackdrop.addEventListener('click', closeFiltersWithFocus);
    }

    window.addEventListener('resize', function () {
        if (!filtersAreOffcanvas()) closeFiltersPanel();
        scheduleRefit();
    });

    if (typeof window.ResizeObserver === 'function') {
        try {
            var canvasResizeObserver = new window.ResizeObserver(scheduleRefit);
            canvasResizeObserver.observe(container);
        } catch (error) {
            /* ResizeObserver is a progressive enhancement; window resize still refits. */
        }
    }

    container.addEventListener('contextmenu', function (event) {
        if (!network) return;
        var rect = container.getBoundingClientRect();
        var pointer = { x: event.clientX - rect.left, y: event.clientY - rect.top };
        var nodeId = null;
        try {
            nodeId = network.getNodeAt(pointer);
        } catch (error) {
            nodeId = null;
        }
        if (nodeId === null || nodeId === undefined) {
            closeContextMenu(false);
            return;
        }
        var node = nodesById[String(nodeId)];
        if (!node) {
            closeContextMenu(false);
            return;
        }
        event.preventDefault();
        closeContextMenu(false);
        try {
            network.selectNodes([node.id]);
        } catch (error) {
            /* selection is non-critical */
        }
        openContextMenu(String(node.id), event.clientX, event.clientY);
    });

    if (contextMenu) {
        contextMenu.addEventListener('click', function (event) {
            var item = closestWithin(event.target, '[data-context-action]', contextMenu);
            if (!item) return;
            var action = item.getAttribute('data-context-action');
            var key = contextNodeKey;
            if (!key) {
                closeContextMenu(false);
                return;
            }
            var node = nodesById[key];
            if (!node) {
                closeContextMenu(false);
                return;
            }
            closeContextMenu(false);
            if (action === 'inspect') {
                navigateToNode(key);
            } else if (action === 'focus') {
                focusNode(key);
            } else if (action === 'copy') {
                copyNodeId(node);
            }
        });

        contextMenu.addEventListener('keydown', function (event) {
            var items = Array.prototype.slice.call(contextMenu.querySelectorAll('.graph-context-item'));
            if (!items.length) return;
            if (event.key === 'Escape' || event.key === 'Esc') {
                event.preventDefault();
                event.stopPropagation();
                closeContextMenu(true);
                return;
            }
            if (event.key === 'Tab') {
                closeContextMenu(false);
                return;
            }
            var index = items.indexOf(document.activeElement);
            if (event.key === 'ArrowDown') {
                event.preventDefault();
                items[(index + 1 + items.length) % items.length].focus();
            } else if (event.key === 'ArrowUp') {
                event.preventDefault();
                items[(index - 1 + items.length) % items.length].focus();
            } else if (event.key === 'Home') {
                event.preventDefault();
                items[0].focus();
            } else if (event.key === 'End') {
                event.preventDefault();
                items[items.length - 1].focus();
            }
        });
    }

    document.addEventListener('click', function (event) {
        if (!contextMenu || contextMenu.hidden) return;
        if (!contextMenu.contains(event.target)) closeContextMenu(false);
    });

    document.addEventListener('keydown', function (event) {
        if (event.key !== 'Escape' && event.key !== 'Esc') return;
        if (contextMenu && !contextMenu.hidden) {
            event.preventDefault();
            closeContextMenu(true);
            return;
        }
        if (bodyEl && bodyEl.classList.contains('filters-open')) {
            event.preventDefault();
            closeFiltersWithFocus();
            return;
        }
        if (bodyEl && detailIsDrawer() && bodyEl.classList.contains('detail-open')) {
            event.preventDefault();
            closeDetailPanel(true);
        }
    });

    document.addEventListener('keydown', function (event) {
        if (event.key !== 'Tab') return;
        if (!bodyEl || !bodyEl.classList.contains('filters-open') || !filtersAreOffcanvas() || !controlsEl) return;
        var focusable = Array.prototype.slice.call(
            controlsEl.querySelectorAll('input, button, select, textarea, a[href], [tabindex]:not([tabindex="-1"])')
        ).filter(function (el) {
            return !el.disabled && !el.hidden && el.offsetParent !== null;
        });
        if (!focusable.length) return;
        var first = focusable[0];
        var last = focusable[focusable.length - 1];
        if (event.shiftKey) {
            if (document.activeElement === first || !controlsEl.contains(document.activeElement)) {
                event.preventDefault();
                last.focus();
            }
        } else if (document.activeElement === last || !controlsEl.contains(document.activeElement)) {
            event.preventDefault();
            first.focus();
        }
    });

    network.on('click', function (params) {
        closeContextMenu(false);
        if (params && params.nodes && params.nodes.length) {
            renderDetail(params.nodes[0]);
        } else {
            showEmptyDetail();
        }
    });

    network.on('zoom', function () {
        closeContextMenu(false);
        updateZoomLevel();
    });

    if (typeof network.on === 'function') {
        network.on('dragStart', function () {
            closeContextMenu(false);
        });
        network.on('stabilizationIterationsDone', freezeAndFit);
        network.on('stabilized', freezeAndFit);
    }
    // Safety net: never let the force simulation keep drifting past a few seconds.
    window.setTimeout(freezeAndFit, 3500);

    initLegendCounts();
    applyTypeFilters();
    applyEdgeFilters();
    updateZoomLevel();
})();
