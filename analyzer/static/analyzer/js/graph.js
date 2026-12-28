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

    function escapeXml(value) {
        return escapeHtml(value);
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

    function plural(count, singular, pluralForm) {
        return count === 1 ? singular : (pluralForm || singular + 's');
    }

    // ------------------------------------------------------------------
    // Graph data (100% preserved — never discarded or fabricated)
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
    // Visual tokens & module header palette (matching reference design)
    // ------------------------------------------------------------------

    var GROUP_NODE_PREFIX = '__group__:';
    var ROOT_GROUP_KEY = 'root';

    var MODULE_PALETTE = [
        '#9B5DE5', // vivid violet
        '#F29F3D', // warm amber/orange
        '#5B72F2', // indigo blue
        '#E85D8E', // crisp rose/pink
        '#3AAED8', // sky teal
        '#D94B64', // crimson
        '#8BC34A', // fresh lime green
        '#64748B', // slate
        '#35A875', // emerald
    ];

    var TYPE_COLOR = {
        file: '#666661',
        class: '#4C8DFF',
        model: '#9270F5',
        function: '#E8B94F',
        method: '#35A875',
        view: '#1F8A9C',
        url: '#FF6B35',
        test: '#999994',
    };
    var TYPE_BG_LIGHT = {
        file: '#F0F0EE',
        class: '#EDF3FF',
        model: '#F2EEFF',
        function: '#FCF6E6',
        method: '#EBF7F1',
        view: '#E8F5F7',
        url: '#FFF1EA',
        test: '#F4F4F2',
    };
    var TYPE_SHAPE = {
        file: 'box',
        model: 'diamond',
        class: 'box',
        view: 'ellipse',
        function: 'dot',
        method: 'dot',
        url: 'triangle',
        test: 'dot',
    };
    var EDGE_COLOR = {
        import: '#4C8DFF',
        call: '#64748B',
        inherit: '#9270F5',
        relation: '#35A875',
        url: '#FF6B35',
        contains: '#B8B8B2',
    };
    var EDGE_PRIORITY = {
        import: 5,
        url: 4,
        inherit: 3,
        relation: 2,
        call: 1,
        contains: 0,
    };

    var FONT_FACE = 'Inter, "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif';
    var MONO_FACE = '"JetBrains Mono", "SFMono-Regular", Consolas, monospace';
    var MIN_ZOOM = 0.08;
    var MAX_ZOOM = 3.5;
    var FIT_MIN_ZOOM = 0.14;
    var FIT_MAX_ZOOM = 1.18;
    var LABEL_ZOOM_THRESHOLD = 0.52;

    var CARD_W = 244;
    var CARD_H = 102;
    var ORPHAN_W = 148;
    var ORPHAN_H = 74;

    var motionQuery = window.matchMedia
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : { matches: false };

    function reducedMotion() {
        return !!(motionQuery && motionQuery.matches);
    }

    function animOptions(extra) {
        if (reducedMotion()) return false;
        var options = { duration: 280, easingFunction: 'easeInOutQuad' };
        if (extra) {
            Object.keys(extra).forEach(function (key) { options[key] = extra[key]; });
        }
        return options;
    }

    // ------------------------------------------------------------------
    // Dynamic repository grouping (derived from real node.file paths)
    // ------------------------------------------------------------------

    function normalizePath(filePath) {
        return String(filePath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
    }

    function deriveGroupDepth() {
        var firstLevel = Object.create(null);
        rawNodes.forEach(function (node) {
            var clean = normalizePath(node.file);
            var parts = clean ? clean.split('/') : [];
            var key = parts.length > 1 ? parts[0] : ROOT_GROUP_KEY;
            firstLevel[key] = (firstLevel[key] || 0) + 1;
        });
        var keys = Object.keys(firstLevel);
        if (keys.length === 1 && keys[0] !== ROOT_GROUP_KEY) return 2;
        for (var i = 0; i < keys.length; i += 1) {
            if (keys[i] !== ROOT_GROUP_KEY && (firstLevel[keys[i]] / rawNodes.length) > 0.8) {
                var subCheck = Object.create(null);
                rawNodes.forEach(function (node) {
                    var parts = normalizePath(node.file).split('/');
                    if (parts[0] === keys[i] && parts.length > 2) {
                        subCheck[parts[0] + '/' + parts[1]] = true;
                    }
                });
                if (Object.keys(subCheck).length >= 2) return 2;
            }
        }
        return 1;
    }

    var groupDepth = deriveGroupDepth();

    function getGroupKeyForNode(node) {
        var clean = normalizePath(node.file);
        if (!clean) return ROOT_GROUP_KEY;
        var parts = clean.split('/');
        if (parts.length <= 1) return ROOT_GROUP_KEY;
        if (groupDepth >= 2 && parts.length >= 3) {
            return parts[0] + '/' + parts[1];
        }
        return parts[0];
    }

    function groupDisplayName(groupKey) {
        if (groupKey === ROOT_GROUP_KEY) return 'root';
        var parts = groupKey.split('/');
        return parts[parts.length - 1] || groupKey;
    }

    function groupFullPathLabel(groupKey) {
        return groupKey === ROOT_GROUP_KEY ? 'root files' : groupKey + '/';
    }

    function isGroupId(id) {
        return typeof id === 'string' && id.indexOf(GROUP_NODE_PREFIX) === 0;
    }

    function groupKeyFromId(id) {
        return id.slice(GROUP_NODE_PREFIX.length);
    }

    function groupIdFromKey(key) {
        return GROUP_NODE_PREFIX + key;
    }

    var groupsMap = Object.create(null);
    var nodeToGroup = Object.create(null);

    rawNodes.forEach(function (node) {
        var nid = String(node.id);
        var gkey = getGroupKeyForNode(node);
        nodeToGroup[nid] = gkey;
        if (!groupsMap[gkey]) {
            groupsMap[gkey] = {
                key: gkey,
                id: groupIdFromKey(gkey),
                name: groupDisplayName(gkey),
                label: groupFullPathLabel(gkey),
                color: '#5B72F2',
                nodes: [],
                files: Object.create(null),
                fileCount: 0,
                typeCounts: Object.create(null),
                deadCount: 0,
                cycleCount: 0,
                isOrphan: false,
                center: { x: 0, y: 0 },
                bounds: null,
            };
        }
        var g = groupsMap[gkey];
        g.nodes.push(node);
        var f = normalizePath(node.file);
        if (f && !g.files[f]) {
            g.files[f] = [];
            g.fileCount += 1;
        }
        if (f) g.files[f].push(node);
        var ntype = String(node.type || 'unknown');
        g.typeCounts[ntype] = (g.typeCounts[ntype] || 0) + 1;
        if (node.dead) g.deadCount += 1;
        if (node.in_cycle) g.cycleCount += 1;
    });

    var groupKeys = Object.keys(groupsMap).sort(function (a, b) {
        if (a === ROOT_GROUP_KEY) return 1;
        if (b === ROOT_GROUP_KEY) return -1;
        return groupsMap[b].nodes.length - groupsMap[a].nodes.length || a.localeCompare(b);
    });

    // Assign crisp module header colors deterministically
    groupKeys.forEach(function (key, idx) {
        groupsMap[key].color = MODULE_PALETTE[idx % MODULE_PALETTE.length];
    });

    // Precompute neighbor adjacency & inter-group dependency table
    var neighborsById = Object.create(null);
    var groupEdgeAgg = Object.create(null);
    var groupInDegree = Object.create(null);
    var groupOutDegree = Object.create(null);
    groupKeys.forEach(function (k) {
        groupInDegree[k] = 0;
        groupOutDegree[k] = 0;
    });

    rawEdges.forEach(function (edge) {
        var s = String(edge.source);
        var t = String(edge.target);
        if (!neighborsById[s]) neighborsById[s] = Object.create(null);
        if (!neighborsById[t]) neighborsById[t] = Object.create(null);
        neighborsById[s][t] = true;
        neighborsById[t][s] = true;

        var sg = nodeToGroup[s];
        var tg = nodeToGroup[t];
        if (sg && tg && sg !== tg) {
            var k = sg + '→' + tg;
            if (!groupEdgeAgg[k]) {
                groupEdgeAgg[k] = {
                    fromKey: sg,
                    toKey: tg,
                    total: 0,
                    counts: Object.create(null),
                    inCycle: false,
                    dominantType: String(edge.type || 'call'),
                };
            }
            var rec = groupEdgeAgg[k];
            var et = String(edge.type || 'call');
            rec.total += 1;
            rec.counts[et] = (rec.counts[et] || 0) + 1;
            if (edge.in_cycle) rec.inCycle = true;
            if ((EDGE_PRIORITY[et] || 0) > (EDGE_PRIORITY[rec.dominantType] || 0)) {
                rec.dominantType = et;
            }
            groupOutDegree[sg] += 1;
            groupInDegree[tg] += 1;
        }
    });

    var orphanGroupKeys = [];
    var connectedGroupKeys = [];
    groupKeys.forEach(function (k) {
        var isOrphan = (groupInDegree[k] === 0 && groupOutDegree[k] === 0);
        groupsMap[k].isOrphan = isOrphan;
        if (isOrphan) orphanGroupKeys.push(k);
        else connectedGroupKeys.push(k);
    });

    var topDependencies = Object.keys(groupEdgeAgg).map(function (k) {
        return groupEdgeAgg[k];
    }).sort(function (a, b) {
        return b.total - a.total;
    });

    // Exploration state
    var expandedGroups = Object.create(null);
    var startExpanded = (groupKeys.length <= 1) || (rawNodes.length <= 30 && groupKeys.length <= 2);
    if (startExpanded) {
        groupKeys.forEach(function (k) { expandedGroups[k] = true; });
    }

    var layoutMode = 'layered'; // 'layered' | 'grid' | 'circular'
    var densityFilter = 'all';  // 'all' | 'heavy' | 'medium' | 'light'
    var showOrphans = connectedGroupKeys.length === 0; // hide orphans when connected modules exist

    var focusedNodeId = null;
    var activeGroupKey = null;
    var activeEdgeKey = null;
    var currentSearchQuery = '';
    var searchMatchSet = Object.create(null);
    var searchMatchGroupCounts = Object.create(null);
    var searchMatches = [];

    // ------------------------------------------------------------------
    // Crisp SVG Module Card generator (renders razor-sharp inside vis)
    // ------------------------------------------------------------------

    function shortText(str, maxLen) {
        var s = String(str == null ? '' : str);
        if (s.length <= maxLen) return s;
        return s.slice(0, maxLen - 1) + '…';
    }

    function buildGroupCardStats(group, visibleCount) {
        var parts = [];
        parts.push(group.fileCount + ' ' + plural(group.fileCount, 'file'));
        var fnCount = (group.typeCounts.function || 0) + (group.typeCounts.method || 0) + (group.typeCounts.view || 0);
        var clsCount = (group.typeCounts.class || 0) + (group.typeCounts.model || 0);
        if (fnCount > 0) parts.push(fnCount + ' fns');
        if (clsCount > 0) parts.push(clsCount + ' cls');
        if (parts.length < 3) parts.push(visibleCount + ' items');
        return parts.slice(0, 3).join(' · ');
    }

    function svgToDataUri(svgString) {
        return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgString);
    }

    function createGroupCardSvg(group, visibleCount, opts) {
        opts = opts || {};
        var isOrphan = group.isOrphan && !opts.hasSearchMatch;
        var isHighlighted = !!(opts.hasSearchMatch || opts.isSelected);
        var isDim = !!opts.isDim;

        if (isOrphan && !isHighlighted) {
            var nameShort = shortText(group.name.toUpperCase(), 16);
            var orphanSvg =
                '<svg xmlns="http://www.w3.org/2000/svg" width="' + ORPHAN_W + '" height="' + ORPHAN_H + '" viewBox="0 0 ' + ORPHAN_W + ' ' + ORPHAN_H + '">' +
                '<rect x="2" y="2" width="' + (ORPHAN_W - 4) + '" height="' + (ORPHAN_H - 4) + '" rx="10" fill="#FFFFFF" stroke="#C8C8C2" stroke-width="1.5" stroke-dasharray="5 4" opacity="' + (isDim ? '0.35' : '0.95') + '"/>' +
                '<g transform="translate(' + (ORPHAN_W / 2 - 8) + ',12)" fill="none" stroke="#666661" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">' +
                '<path d="M8 1 1 5v6l7 4 7-4V5L8 1z"/><path d="M1 5l7 4 7-4M8 9v6"/>' +
                '</g>' +
                '<text x="' + (ORPHAN_W / 2) + '" y="46" text-anchor="middle" font-family="Inter, Segoe UI, sans-serif" font-size="11.5" font-weight="700" fill="#333330" letter-spacing="0.04em">' + escapeXml(nameShort) + '</text>' +
                '<text x="' + (ORPHAN_W / 2) + '" y="62" text-anchor="middle" font-family="JetBrains Mono, Consolas, monospace" font-size="9.5" fill="#777772">' + visibleCount + ' ' + plural(visibleCount, 'item') + '</text>' +
                '</svg>';
            return svgToDataUri(orphanSvg);
        }

        var w = CARD_W;
        var h = CARD_H;
        var headerH = 34;
        var headerColor = isDim ? '#B8B8B2' : group.color;
        var borderColor = isHighlighted ? '#FF6B35' : (group.cycleCount > 0 ? '#E45B5B' : '#DCDCD7');
        var borderWidth = isHighlighted ? 2.5 : 1.25;
        var title = shortText(group.name.toUpperCase().replace(/[^A-Z0-9_/-]/g, '_'), 20);
        var statsText = buildGroupCardStats(group, visibleCount);
        var footerText = opts.hasSearchMatch
            ? ('▸ ' + opts.matchCount + ' ' + plural(opts.matchCount, 'match', 'matches') + ' · Click to expand')
            : '▸ Show elements';
        var footerColor = opts.hasSearchMatch ? '#B54010' : '#777772';
        var opacityAttr = isDim ? ' opacity="0.32"' : '';

        var svg =
            '<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + (h + 8) + '" viewBox="0 0 ' + w + ' ' + (h + 8) + '">' +
            '<g' + opacityAttr + '>' +
            '<rect x="4" y="6" width="' + (w - 8) + '" height="' + (h - 2) + '" rx="10" fill="#090909" opacity="0.06"/>' +
            '<rect x="2" y="2" width="' + (w - 4) + '" height="' + (h - 4) + '" rx="10" fill="#FFFFFF" stroke="' + borderColor + '" stroke-width="' + borderWidth + '"/>' +
            '<clipPath id="hdr"><rect x="2" y="2" width="' + (w - 4) + '" height="' + (h - 4) + '" rx="10"/></clipPath>' +
            '<rect x="2" y="2" width="' + (w - 4) + '" height="' + headerH + '" fill="' + headerColor + '" clip-path="url(#hdr)"/>' +
            '<text x="14" y="24" font-family="Inter, Segoe UI, sans-serif" font-size="12.5" font-weight="700" fill="#FFFFFF" letter-spacing="0.03em">' + escapeXml(title) + '</text>' +
            '<rect x="' + (w - 28) + '" y="9" width="18" height="18" rx="4" fill="rgba(255,255,255,0.22)"/>' +
            '<path d="M' + (w - 22) + ' 21 L' + (w - 16) + ' 15 M' + (w - 20) + ' 15 H' + (w - 16) + ' V19" fill="none" stroke="#FFFFFF" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>' +
            '<text x="14" y="57" font-family="JetBrains Mono, Consolas, monospace" font-size="11" fill="#555550">' + escapeXml(statsText) + '</text>' +
            '<line x1="12" y1="70" x2="' + (w - 12) + '" y2="70" stroke="#EEEEEA" stroke-width="1"/>' +
            '<text x="14" y="87" font-family="Inter, Segoe UI, sans-serif" font-size="10.5" font-weight="500" fill="' + footerColor + '">' + escapeXml(footerText) + '</text>' +
            '</g>' +
            '</svg>';
        return svgToDataUri(svg);
    }

    // ------------------------------------------------------------------
    // Layered / Grid / Circular layout engine
    // ------------------------------------------------------------------

    function layoutGroupMetrics(group) {
        var fileKeys = Object.keys(group.files).sort();
        var count = group.nodes.length;
        if (count <= 1) {
            return { width: 260, height: 160, cols: 1, orderedFiles: fileKeys, colWidth: 230, rowHeight: 68 };
        }
        var totalFiles = Math.max(fileKeys.length, 1);
        var cols = Math.min(totalFiles, Math.max(1, Math.ceil(Math.sqrt(count / 3.2))));
        cols = Math.min(cols, 5);
        var colWidth = 230;
        var rowHeight = 68;
        var colHeights = new Array(cols);
        for (var c = 0; c < cols; c += 1) colHeights[c] = 0;

        var orderedFiles = fileKeys.slice().sort(function (a, b) {
            return group.files[b].length - group.files[a].length || a.localeCompare(b);
        });

        orderedFiles.forEach(function (fk) {
            var minCol = 0;
            for (var j = 1; j < cols; j += 1) {
                if (colHeights[j] < colHeights[minCol]) minCol = j;
            }
            colHeights[minCol] += group.files[fk].length * rowHeight + 44;
        });

        var maxColH = 0;
        colHeights.forEach(function (h) { if (h > maxColH) maxColH = h; });
        return {
            width: Math.max(310, cols * colWidth + 72),
            height: Math.max(210, maxColH + 86),
            cols: cols,
            orderedFiles: orderedFiles,
            colWidth: colWidth,
            rowHeight: rowHeight,
        };
    }

    function computeLayeredColumns(visibleKeys) {
        // Assign topological column (left = high out / low in, right = sinks)
        var colOf = Object.create(null);
        var inDeg = Object.create(null);
        var outList = Object.create(null);
        visibleKeys.forEach(function (k) {
            colOf[k] = 0;
            inDeg[k] = 0;
            outList[k] = [];
        });

        Object.keys(groupEdgeAgg).forEach(function (ek) {
            var rec = groupEdgeAgg[ek];
            if (colOf[rec.fromKey] === undefined || colOf[rec.toKey] === undefined) return;
            inDeg[rec.toKey] += 1;
            outList[rec.fromKey].push(rec.toKey);
        });

        // Longest-path layering with cycle safety cap
        var maxCol = Math.min(4, Math.max(1, visibleKeys.length - 1));
        for (var pass = 0; pass < visibleKeys.length + 2; pass += 1) {
            var changed = false;
            visibleKeys.forEach(function (u) {
                outList[u].forEach(function (v) {
                    if (colOf[v] <= colOf[u] && colOf[u] + 1 <= maxCol) {
                        colOf[v] = colOf[u] + 1;
                        changed = true;
                    }
                });
            });
            if (!changed) break;
        }

        // Group into columns
        var columns = [];
        visibleKeys.forEach(function (k) {
            var c = colOf[k];
            if (!columns[c]) columns[c] = [];
            columns[c].push(k);
        });
        columns = columns.filter(function (c) { return c && c.length; });
        columns.forEach(function (col) {
            col.sort(function (a, b) {
                return (groupsMap[b].nodes.length - groupsMap[a].nodes.length) || a.localeCompare(b);
            });
        });
        return columns;
    }

    function computeGroupAndNodePositions() {
        var activeKeys = groupKeys.filter(function (k) {
            if (!showOrphans && groupsMap[k].isOrphan && !expandedGroups[k] && !(currentSearchQuery && searchMatchGroupCounts[k])) {
                return false;
            }
            return true;
        });

        var connectedVisible = activeKeys.filter(function (k) { return !groupsMap[k].isOrphan || expandedGroups[k]; });
        var orphanVisible = activeKeys.filter(function (k) { return groupsMap[k].isOrphan && !expandedGroups[k]; });

        var nodePositions = Object.create(null);
        var metricsMap = Object.create(null);
        activeKeys.forEach(function (k) {
            metricsMap[k] = layoutGroupMetrics(groupsMap[k]);
        });

        var maxBottom = 0;

        if (layoutMode === 'layered' && connectedVisible.length > 0 && !Object.keys(expandedGroups).length) {
            // Crisp left-to-right layered architecture layout matching the reference
            var columns = computeLayeredColumns(connectedVisible);
            var colGap = 370;
            var rowGap = 152;
            var totalW = (columns.length - 1) * colGap;

            columns.forEach(function (col, cIdx) {
                var cx = -totalW / 2 + cIdx * colGap;
                var totalH = (col.length - 1) * rowGap;
                col.forEach(function (gkey, rIdx) {
                    var cy = -totalH / 2 + rIdx * rowGap;
                    var g = groupsMap[gkey];
                    g.center = { x: cx, y: cy };
                    g.bounds = {
                        left: cx - CARD_W / 2,
                        right: cx + CARD_W / 2,
                        top: cy - CARD_H / 2,
                        bottom: cy + CARD_H / 2,
                        width: CARD_W,
                        height: CARD_H,
                    };
                    if (g.bounds.bottom > maxBottom) maxBottom = g.bounds.bottom;
                });
            });
        } else if (layoutMode === 'circular' && connectedVisible.length > 1 && !Object.keys(expandedGroups).length) {
            var radius = Math.max(260, connectedVisible.length * 72);
            connectedVisible.forEach(function (gkey, idx) {
                var angle = (Math.PI * 2 * idx) / connectedVisible.length - Math.PI / 2;
                var cx = Math.cos(angle) * radius * 1.25;
                var cy = Math.sin(angle) * radius * 0.88;
                var g = groupsMap[gkey];
                g.center = { x: cx, y: cy };
                g.bounds = {
                    left: cx - CARD_W / 2,
                    right: cx + CARD_W / 2,
                    top: cy - CARD_H / 2,
                    bottom: cy + CARD_H / 2,
                    width: CARD_W,
                    height: CARD_H,
                };
                if (g.bounds.bottom > maxBottom) maxBottom = g.bounds.bottom;
            });
        } else {
            // Balanced shelf-packing grid (handles expanded groups cleanly with zero overlap!)
            var boxGapX = 110;
            var boxGapY = 92;
            var items = connectedVisible.map(function (k) {
                var g = groupsMap[k];
                var isExp = !!expandedGroups[k];
                var m = metricsMap[k];
                return { key: k, group: g, isExp: isExp, w: isExp ? m.width : CARD_W, h: isExp ? m.height : CARD_H, metrics: m };
            });

            var totalArea = 0;
            items.forEach(function (it) { totalArea += (it.w + boxGapX) * (it.h + boxGapY); });
            var targetRowWidth = Math.max(760, Math.sqrt(totalArea * 1.42));

            var rows = [];
            var currentRow = { items: [], width: 0, height: 0 };
            items.forEach(function (it) {
                var needed = currentRow.items.length ? it.w + boxGapX : it.w;
                if (currentRow.items.length && (currentRow.width + needed > targetRowWidth)) {
                    rows.push(currentRow);
                    currentRow = { items: [it], width: it.w, height: it.h };
                } else {
                    currentRow.items.push(it);
                    currentRow.width += needed;
                    if (it.h > currentRow.height) currentRow.height = it.h;
                }
            });
            if (currentRow.items.length) rows.push(currentRow);

            var totalH = 0;
            rows.forEach(function (r, idx) { totalH += r.height + (idx > 0 ? boxGapY : 0); });
            var curY = -totalH / 2;

            rows.forEach(function (row) {
                var curX = -row.width / 2;
                row.items.forEach(function (it) {
                    var cx = curX + it.w / 2;
                    var cy = curY + row.height / 2;
                    it.group.center = { x: cx, y: cy };
                    it.group.bounds = {
                        left: cx - it.w / 2,
                        right: cx + it.w / 2,
                        top: cy - it.h / 2,
                        bottom: cy + it.h / 2,
                        width: it.w,
                        height: it.h,
                    };
                    if (it.isExp) {
                        placeNodesInsideGroup(it.group, it.metrics, cx, cy, it.w, it.h, nodePositions);
                    }
                    if (it.group.bounds.bottom > maxBottom) maxBottom = it.group.bounds.bottom;
                    curX += it.w + boxGapX;
                });
                curY += row.height + boxGapY;
            });
        }

        // Place visible orphan modules cleanly in a bottom tray row
        if (orphanVisible.length) {
            var oGap = 36;
            var oCols = Math.min(orphanVisible.length, 6);
            var oRowW = oCols * ORPHAN_W + (oCols - 1) * oGap;
            var oBaseY = connectedVisible.length ? maxBottom + 110 : 0;
            orphanVisible.forEach(function (gkey, idx) {
                var col = idx % oCols;
                var row = Math.floor(idx / oCols);
                var cx = -oRowW / 2 + col * (ORPHAN_W + oGap) + ORPHAN_W / 2;
                var cy = oBaseY + row * (ORPHAN_H + 28);
                var g = groupsMap[gkey];
                g.center = { x: cx, y: cy };
                g.bounds = {
                    left: cx - ORPHAN_W / 2,
                    right: cx + ORPHAN_W / 2,
                    top: cy - ORPHAN_H / 2,
                    bottom: cy + ORPHAN_H / 2,
                    width: ORPHAN_W,
                    height: ORPHAN_H,
                };
            });
        }

        return { nodePositions: nodePositions, activeKeys: activeKeys };
    }

    var TYPE_ORDER = {
        file: 0,
        url: 1,
        view: 2,
        model: 3,
        class: 4,
        function: 5,
        method: 6,
        test: 7,
    };

    function placeNodesInsideGroup(group, metrics, cx, cy, boxW, boxH, outPositions) {
        var orderedFiles = metrics.orderedFiles || [];
        if (!orderedFiles.length) {
            var cols = Math.max(1, Math.ceil(Math.sqrt(group.nodes.length)));
            group.nodes.forEach(function (node, idx) {
                var col = idx % cols;
                var row = Math.floor(idx / cols);
                outPositions[String(node.id)] = {
                    x: cx - (cols - 1) * 90 + col * 180,
                    y: cy - 40 + row * 72,
                };
            });
            return;
        }

        var colsCount = metrics.cols || 1;
        var colWidth = metrics.colWidth || 230;
        var rowHeight = metrics.rowHeight || 68;
        var colBuckets = [];
        var colHeights = [];
        for (var c = 0; c < colsCount; c += 1) {
            colBuckets.push([]);
            colHeights.push(0);
        }

        orderedFiles.forEach(function (fk) {
            var minCol = 0;
            for (var j = 1; j < colsCount; j += 1) {
                if (colHeights[j] < colHeights[minCol]) minCol = j;
            }
            colBuckets[minCol].push(fk);
            colHeights[minCol] += group.files[fk].length * rowHeight + 44;
        });

        var startX = cx - ((colsCount - 1) * colWidth) / 2;

        colBuckets.forEach(function (bucket, colIdx) {
            var colX = startX + colIdx * colWidth;
            var totalH = colHeights[colIdx] - 44;
            var y = cy - totalH / 2 + 28;
            bucket.forEach(function (fk) {
                var fileNodes = group.files[fk].slice().sort(function (a, b) {
                    var ta = TYPE_ORDER[a.type] !== undefined ? TYPE_ORDER[a.type] : 9;
                    var tb = TYPE_ORDER[b.type] !== undefined ? TYPE_ORDER[b.type] : 9;
                    if (ta !== tb) return ta - tb;
                    return (Number(a.lineno) || 0) - (Number(b.lineno) || 0);
                });
                fileNodes.forEach(function (node) {
                    var indent = node.type === 'method' ? 24 : (node.type === 'function' || node.type === 'test' ? 12 : 0);
                    outPositions[String(node.id)] = {
                        x: colX + indent,
                        y: y,
                    };
                    y += rowHeight;
                });
                y += 44;
            });
        });
    }

    // ------------------------------------------------------------------
    // Edge density helpers
    // ------------------------------------------------------------------

    function edgeWeightTier(count) {
        if (count > 20) return 'heavy';
        if (count >= 5) return 'medium';
        return 'light';
    }

    function matchesDensity(count) {
        if (densityFilter === 'all') return true;
        return edgeWeightTier(count) === densityFilter;
    }

    // ------------------------------------------------------------------
    // Build vis-network DataSets
    // ------------------------------------------------------------------

    var visNodes = new vis.DataSet();
    var visEdges = new vis.DataSet();
    var network;
    var currentZoomScale = 1;
    var currentRenderedNodes = [];
    var currentGroupBounds = [];
    var currentEdgeMetaMap = Object.create(null);
    var minimapItems = [];

    function activeTypeSet() {
        var active = Object.create(null);
        var toggles = document.querySelectorAll('.type-toggle');
        if (!toggles.length) return null;
        Array.prototype.forEach.call(toggles, function (toggle) {
            if (toggle.checked) active[toggle.value] = true;
        });
        return active;
    }

    function activeEdgeSet() {
        var active = Object.create(null);
        var toggles = document.querySelectorAll('.edge-toggle');
        if (!toggles.length) return null;
        Array.prototype.forEach.call(toggles, function (toggle) {
            if (toggle.checked) active[toggle.value] = true;
        });
        return active;
    }

    function isDimmedNode(nid) {
        if (!focusedNodeId) return false;
        if (nid === focusedNodeId) return false;
        var nbrs = neighborsById[focusedNodeId];
        return !(nbrs && nbrs[nid]);
    }

    function groupTooltip(group, visibleCount) {
        var parts = [
            '<strong>' + escapeHtml(group.label) + '</strong>',
            visibleCount + ' of ' + group.nodes.length + ' ' + plural(group.nodes.length, 'node')
                + ' · ' + group.fileCount + ' ' + plural(group.fileCount, 'file'),
        ];
        var typeBreakdown = Object.keys(group.typeCounts).sort().map(function (t) {
            return group.typeCounts[t] + ' ' + t;
        }).join(', ');
        if (typeBreakdown) parts.push(escapeHtml(typeBreakdown));
        if (group.deadCount) parts.push(group.deadCount + ' dead-code ' + plural(group.deadCount, 'candidate'));
        if (group.cycleCount) parts.push(group.cycleCount + ' in circular imports');
        parts.push('<em>Click to expand module</em>');
        return parts.join('<br>');
    }

    function nodeTitle(node) {
        var lines = [
            '<strong>' + escapeHtml(node.label == null ? node.id : node.label) + '</strong>',
            escapeHtml(node.type || 'node') + (node.file ? ' · ' + escapeHtml(node.file) : ''),
        ];
        if (node.dead) lines.push('<span style="color:#B33030">Dead-code candidate</span>');
        if (node.in_cycle) lines.push('<span style="color:#7A5A0A">In circular import</span>');
        return lines.join('<br>');
    }

    function nodeBaseLabel(node) {
        var rawLabel = node.label == null ? String(node.id) : String(node.label);
        if (node.type === 'file') {
            var parts = rawLabel.replace(/\\/g, '/').split('/');
            return shortText(parts[parts.length - 1] || rawLabel, 26);
        }
        return shortText(rawLabel, 24);
    }

    function buildGroupVisNode(group, visibleCount) {
        var matchCount = searchMatchGroupCounts[group.key] || 0;
        var hasSearchMatch = currentSearchQuery && matchCount > 0;
        var isEdgeHighlight = activeEdgeKey && (activeEdgeKey.indexOf(group.key + '→') === 0 || activeEdgeKey.indexOf('→' + group.key) !== -1);
        var isDim = (!!focusedNodeId && !(neighborsById[focusedNodeId] && group.nodes.some(function (n) {
            return neighborsById[focusedNodeId][String(n.id)];
        }))) || (!!activeEdgeKey && !isEdgeHighlight);

        var svgUrl = createGroupCardSvg(group, visibleCount, {
            hasSearchMatch: hasSearchMatch,
            matchCount: matchCount,
            isSelected: activeGroupKey === group.key || isEdgeHighlight,
            isDim: isDim,
        });

        var isOrphanCard = group.isOrphan && !hasSearchMatch;
        return {
            id: group.id,
            x: group.center.x,
            y: group.center.y,
            fixed: { x: true, y: true },
            shape: 'image',
            image: svgUrl,
            size: isOrphanCard ? ORPHAN_H / 2 : (CARD_H + 8) / 2,
            label: undefined,
            title: groupTooltip(group, visibleCount),
            _kind: 'group',
            _groupKey: group.key,
        };
    }

    function buildIndividualVisNode(node, pos, hideMinorLabel) {
        var nid = String(node.id);
        var color = TYPE_COLOR[node.type] || '#666661';
        var bg = TYPE_BG_LIGHT[node.type] || '#F0F0EE';
        var isFocused = focusedNodeId === nid;
        var isSearchHit = currentSearchQuery && !!searchMatchSet[nid];
        var isDim = isDimmedNode(nid) || (currentSearchQuery && !isSearchHit && !isFocused);
        var isBox = node.type === 'file' || node.type === 'class';
        var showLabel = isFocused || isSearchHit || !hideMinorLabel
            || node.type === 'file' || node.type === 'class' || node.type === 'model' || node.type === 'view';

        var size = node.type === 'file' ? 18
            : (node.type === 'model' ? 14 : (node.type === 'method' ? 10 : 12));

        var border = isFocused || isSearchHit
            ? '#FF6B35'
            : (node.dead ? '#E45B5B' : (node.in_cycle ? '#E8B94F' : color));

        return {
            id: node.id,
            x: pos ? pos.x : 0,
            y: pos ? pos.y : 0,
            shape: TYPE_SHAPE[node.type] || 'dot',
            size: size,
            margin: isBox ? { top: 6, right: 10, bottom: 6, left: 10 } : undefined,
            shapeProperties: {
                borderRadius: isBox ? 6 : undefined,
                borderDashes: node.in_cycle ? [4, 3] : false,
            },
            label: showLabel ? nodeBaseLabel(node) : ' ',
            title: nodeTitle(node),
            borderWidth: (isFocused || isSearchHit) ? 3 : ((node.dead || node.in_cycle) ? 2.5 : 1.5),
            borderWidthSelected: 3,
            color: {
                background: isDim ? '#F0F0EE' : (isBox ? bg : color),
                border: isDim ? '#DCDCD8' : border,
                highlight: { background: isBox ? '#FFF1EA' : color, border: '#FF6B35' },
                hover: { background: isBox ? '#FFF7F2' : color, border: '#FF6B35' },
            },
            font: {
                color: isDim ? '#B0B0AA' : (isFocused || isSearchHit ? '#151515' : '#333330'),
                size: (isFocused || isSearchHit) ? 13 : (node.type === 'file' ? 12 : 11),
                face: node.type === 'file' ? MONO_FACE : FONT_FACE,
                background: (!isBox && showLabel && !isDim) ? 'rgba(247, 247, 245, 0.9)' : undefined,
            },
            _kind: 'individual',
            _type: node.type,
            _rawLabel: nodeBaseLabel(node),
        };
    }

    function updateOrphanButton() {
        var btn = document.getElementById('btn-toggle-orphans');
        var label = document.getElementById('orphan-toggle-label');
        if (!btn || !label) return;
        if (!orphanGroupKeys.length) {
            btn.hidden = true;
            return;
        }
        btn.hidden = false;
        btn.setAttribute('aria-pressed', String(showOrphans));
        btn.classList.toggle('is-active', showOrphans);
        label.textContent = (showOrphans ? 'Hide ' : 'Show ') + orphanGroupKeys.length + ' ' + plural(orphanGroupKeys.length, 'orphan');
    }

    function rebuildGraphData(options) {
        options = options || {};
        var activeTypes = activeTypeSet();
        var activeEdges = activeEdgeSet();
        var layoutResult = computeGroupAndNodePositions();
        var nodePositions = layoutResult.nodePositions;
        var activeKeys = layoutResult.activeKeys;
        var activeKeySet = Object.create(null);
        activeKeys.forEach(function (k) { activeKeySet[k] = true; });
        var hideMinorLabels = currentZoomScale < LABEL_ZOOM_THRESHOLD;

        var nextNodes = [];
        var visibleIndividualCount = 0;
        var expandedGroupCount = 0;
        currentGroupBounds = [];
        minimapItems = [];

        activeKeys.forEach(function (gkey) {
            var group = groupsMap[gkey];
            var matchingNodes = group.nodes.filter(function (node) {
                return !activeTypes || !!activeTypes[String(node.type || '')];
            });
            if (!matchingNodes.length) return;

            if (group.bounds) {
                minimapItems.push({
                    bounds: group.bounds,
                    color: group.isOrphan && !expandedGroups[gkey] ? '#888882' : group.color,
                });
            }

            if (expandedGroups[gkey]) {
                expandedGroupCount += 1;
                if (group.bounds) {
                    currentGroupBounds.push({
                        key: gkey,
                        label: group.label,
                        count: matchingNodes.length,
                        color: group.color,
                        bounds: group.bounds,
                    });
                }
                matchingNodes.forEach(function (node) {
                    visibleIndividualCount += 1;
                    nextNodes.push(buildIndividualVisNode(node, nodePositions[String(node.id)], hideMinorLabels));
                });
            } else {
                nextNodes.push(buildGroupVisNode(group, matchingNodes.length));
            }
        });

        // Build individual + aggregated inter-module edges
        var nextEdges = [];
        var aggBuckets = Object.create(null);
        var visibleEdgeCount = 0;
        currentEdgeMetaMap = Object.create(null);

        rawEdges.forEach(function (edge, index) {
            var etype = String(edge.type || 'call');
            if (activeEdges && !activeEdges[etype]) return;

            var srcNode = nodesById[String(edge.source)];
            var dstNode = nodesById[String(edge.target)];
            if (!srcNode || !dstNode) return;
            if (activeTypes && (!activeTypes[String(srcNode.type || '')] || !activeTypes[String(dstNode.type || '')])) {
                return;
            }

            var srcId = String(edge.source);
            var dstId = String(edge.target);
            var srcG = nodeToGroup[srcId];
            var dstG = nodeToGroup[dstId];
            if (!activeKeySet[srcG] || !activeKeySet[dstG]) return;

            var srcExp = !!expandedGroups[srcG];
            var dstExp = !!expandedGroups[dstG];

            if (srcExp && dstExp) {
                visibleEdgeCount += 1;
                var baseColor = edge.in_cycle ? '#E45B5B' : (EDGE_COLOR[etype] || '#64748B');
                var isConnected = focusedNodeId && (srcId === focusedNodeId || dstId === focusedNodeId);
                var opacity = focusedNodeId
                    ? (isConnected ? 0.96 : 0.08)
                    : (etype === 'call' ? 0.34 : (etype === 'contains' ? 0.28 : 0.78));
                var width = isConnected
                    ? (edge.in_cycle ? 3 : 2.2)
                    : (edge.in_cycle ? 2.5 : (etype === 'call' ? 1 : 1.5));

                nextEdges.push({
                    id: 'e' + index,
                    from: edge.source,
                    to: edge.target,
                    color: {
                        color: baseColor,
                        opacity: opacity,
                        highlight: '#FF6B35',
                        hover: '#FF6B35',
                    },
                    width: width,
                    dashes: etype === 'contains' ? [2, 3] : (etype === 'inherit' ? [6, 4] : false),
                    arrows: etype === 'import' ? '' : { to: { enabled: true, scaleFactor: 0.52 } },
                    smooth: { type: 'curvedCW', roundness: 0.08 },
                    title: escapeHtml(edge.label || etype),
                    _kind: 'individual',
                    _type: etype,
                });
            } else {
                var mappedFrom = srcExp ? srcNode.id : groupIdFromKey(srcG);
                var mappedTo = dstExp ? dstNode.id : groupIdFromKey(dstG);
                if (String(mappedFrom) === String(mappedTo)) return;
                var aggKey = srcG + '→' + dstG;
                var bucketKey = String(mappedFrom) + '→' + String(mappedTo);
                if (!aggBuckets[bucketKey]) {
                    aggBuckets[bucketKey] = {
                        from: mappedFrom,
                        to: mappedTo,
                        fromGroup: srcG,
                        toGroup: dstG,
                        aggKey: aggKey,
                        total: 0,
                        counts: Object.create(null),
                        inCycle: false,
                        dominantType: etype,
                    };
                }
                var bucket = aggBuckets[bucketKey];
                bucket.total += 1;
                bucket.counts[etype] = (bucket.counts[etype] || 0) + 1;
                if (edge.in_cycle) bucket.inCycle = true;
                if ((EDGE_PRIORITY[etype] || 0) > (EDGE_PRIORITY[bucket.dominantType] || 0)) {
                    bucket.dominantType = etype;
                }
            }
        });

        var isLayered = layoutMode === 'layered' && expandedGroupCount === 0;
        var visibleAggCount = 0;

        Object.keys(aggBuckets).forEach(function (bucketKey, idx) {
            var b = aggBuckets[bucketKey];
            if (!matchesDensity(b.total)) return;
            visibleAggCount += 1;
            visibleEdgeCount += b.total;

            var tier = edgeWeightTier(b.total);
            var isSelectedEdge = activeEdgeKey && activeEdgeKey === b.aggKey;
            var isConnectedToFocus = focusedNodeId && (String(b.from) === focusedNodeId || String(b.to) === focusedNodeId);
            var edgeColor = isSelectedEdge
                ? '#FF6B35'
                : (b.inCycle ? '#E45B5B' : (tier === 'heavy' ? '#35A875' : (tier === 'medium' ? '#5A6B82' : '#B9B9B2')));
            var edgeWidth = isSelectedEdge ? 3.2 : (tier === 'heavy' ? 2.8 : (tier === 'medium' ? 1.9 : 1.25));
            var edgeOpacity = (activeEdgeKey && !isSelectedEdge)
                ? 0.14
                : (focusedNodeId ? (isConnectedToFocus ? 0.95 : 0.1) : (tier === 'light' ? 0.72 : 0.92));

            var eid = 'agg:' + idx;
            currentEdgeMetaMap[eid] = b;

            var breakdown = Object.keys(b.counts).sort(function (x, y) {
                return (EDGE_PRIORITY[y] || 0) - (EDGE_PRIORITY[x] || 0);
            }).map(function (t) {
                return b.counts[t] + ' ' + t;
            }).join(' · ');

            nextEdges.push({
                id: eid,
                from: b.from,
                to: b.to,
                label: String(b.total),
                title: escapeHtml(groupsMap[b.fromGroup].name + ' → ' + groupsMap[b.toGroup].name + ' (' + breakdown + ')'),
                color: {
                    color: edgeColor,
                    opacity: edgeOpacity,
                    highlight: '#FF6B35',
                    hover: '#FF6B35',
                },
                font: {
                    color: isSelectedEdge ? '#B54010' : '#4A4A46',
                    size: 10,
                    face: MONO_FACE,
                    background: 'rgba(247, 247, 245, 0.94)',
                    strokeWidth: 0,
                },
                width: edgeWidth,
                dashes: (tier === 'heavy' && !isSelectedEdge) ? [6, 4] : (b.dominantType === 'inherit' ? [5, 4] : false),
                arrows: { to: { enabled: true, scaleFactor: 0.65 } },
                smooth: isLayered
                    ? { type: 'cubicBezier', forceDirection: 'horizontal', roundness: 0.42 }
                    : { type: 'curvedCW', roundness: 0.14 },
                _kind: 'aggregate',
                _aggKey: b.aggKey,
                _count: b.total,
            });
        });

        currentRenderedNodes = nextNodes;
        visNodes.clear();
        visEdges.clear();
        visNodes.add(nextNodes);
        visEdges.add(nextEdges);

        setText(typeSummary, visibleIndividualCount + ' of ' + rawNodes.length + ' nodes');
        setText(edgeSummary, visibleEdgeCount + ' of ' + rawEdges.length + ' edges');
        setById(
            'graph-toolbar-status',
            activeKeys.length + ' / ' + groupKeys.length + ' modules · '
            + (expandedGroupCount ? visibleEdgeCount + ' edges' : visibleAggCount + ' / ' + topDependencies.length + ' links')
            + (currentSearchQuery ? ' · ' + searchMatches.length + ' matches' : '')
        );

        updateOrphanButton();
        updateLevelIndicator(expandedGroupCount);
        updateViewButtons(expandedGroupCount);

        if (options.fit && network) {
            fitView({ animation: options.animate ? animOptions({ duration: 300 }) : false });
        }
        renderMinimap();
    }

    function updateLevelIndicator(expandedCount) {
        var pill = document.getElementById('graph-level-pill');
        var meta = document.getElementById('graph-level-meta');
        var collapseBtn = document.getElementById('btn-collapse-all');
        var totalGroups = groupKeys.length;

        if (expandedCount === 0) {
            setText(pill, 'Level 1 · ' + (layoutMode.charAt(0).toUpperCase() + layoutMode.slice(1)) + ' overview');
            setText(meta, rawNodes.length + ' total nodes · ' + rawEdges.length + ' edges');
            if (collapseBtn) collapseBtn.hidden = true;
        } else if (expandedCount < totalGroups) {
            setText(pill, 'Level 2 · Exploring modules');
            setText(meta, expandedCount + ' of ' + totalGroups + ' expanded');
            if (collapseBtn) collapseBtn.hidden = false;
        } else {
            setText(pill, focusedNodeId ? 'Level 3 · Node focus' : 'Level 2 · All expanded');
            setText(meta, rawNodes.length + ' nodes · ' + rawEdges.length + ' edges');
            if (collapseBtn) collapseBtn.hidden = totalGroups <= 1;
        }
    }

    function updateViewButtons(expandedCount) {
        var overviewBtn = document.getElementById('btn-view-overview');
        var expandAllBtn = document.getElementById('btn-expand-all');
        var isOverview = expandedCount === 0;
        var isAllExpanded = expandedCount === groupKeys.length;
        if (overviewBtn) {
            overviewBtn.classList.toggle('is-active', isOverview);
            overviewBtn.setAttribute('aria-pressed', String(isOverview));
        }
        if (expandAllBtn) {
            expandAllBtn.classList.toggle('is-active', isAllExpanded);
            expandAllBtn.setAttribute('aria-pressed', String(isAllExpanded));
        }
    }

    // ------------------------------------------------------------------
    // Live minimap renderer
    // ------------------------------------------------------------------

    var minimapCanvas = document.getElementById('graph-minimap');

    function renderMinimap() {
        if (!minimapCanvas || !network || !minimapItems.length) return;
        var ctx = minimapCanvas.getContext('2d');
        if (!ctx) return;
        var mw = minimapCanvas.width;
        var mh = minimapCanvas.height;
        ctx.clearRect(0, 0, mw, mh);
        ctx.fillStyle = '#FFFFFF';
        ctx.fillRect(0, 0, mw, mh);

        var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
        minimapItems.forEach(function (it) {
            if (it.bounds.left < minX) minX = it.bounds.left;
            if (it.bounds.right > maxX) maxX = it.bounds.right;
            if (it.bounds.top < minY) minY = it.bounds.top;
            if (it.bounds.bottom > maxY) maxY = it.bounds.bottom;
        });
        if (!isFinite(minX) || maxX <= minX || maxY <= minY) return;

        var pad = 12;
        var rangeX = maxX - minX;
        var rangeY = maxY - minY;
        var scale = Math.min((mw - pad * 2) / rangeX, (mh - pad * 2) / rangeY);
        var offsetX = (mw - rangeX * scale) / 2 - minX * scale;
        var offsetY = (mh - rangeY * scale) / 2 - minY * scale;

        minimapItems.forEach(function (it) {
            var x = it.bounds.left * scale + offsetX;
            var y = it.bounds.top * scale + offsetY;
            var w = Math.max(6, it.bounds.width * scale);
            var h = Math.max(4, it.bounds.height * scale);
            ctx.fillStyle = it.color;
            ctx.fillRect(x, y, w, h);
        });

        // Draw current viewport outline
        try {
            var rect = container.getBoundingClientRect();
            var tl = network.DOMtoCanvas({ x: 0, y: 0 });
            var br = network.DOMtoCanvas({ x: rect.width, y: rect.height });
            var vx = tl.x * scale + offsetX;
            var vy = tl.y * scale + offsetY;
            var vw = (br.x - tl.x) * scale;
            var vh = (br.y - tl.y) * scale;
            ctx.strokeStyle = 'rgba(21, 21, 21, 0.35)';
            ctx.lineWidth = 1.5;
            ctx.fillStyle = 'rgba(9, 9, 9, 0.04)';
            ctx.fillRect(vx, vy, vw, vh);
            ctx.strokeRect(vx, vy, vw, vh);
        } catch (error) {
            /* viewport projection optional */
        }
    }

    // ------------------------------------------------------------------
    // Initialize vis.Network
    // ------------------------------------------------------------------

    try {
        network = new vis.Network(
            container,
            { nodes: visNodes, edges: visEdges },
            {
                physics: { enabled: false },
                interaction: {
                    hover: true,
                    tooltipDelay: 110,
                    zoomSpeed: 0.78,
                    navigationButtons: false,
                    keyboard: false,
                },
                edges: {
                    selectionWidth: 1.5,
                    hoverWidth: 1.2,
                },
            }
        );

        network.on('beforeDrawing', function (ctx) {
            if (!currentGroupBounds.length) return;
            currentGroupBounds.forEach(function (entry) {
                var b = entry.bounds;
                var r = 14;
                ctx.save();
                ctx.beginPath();
                ctx.moveTo(b.left + r, b.top);
                ctx.lineTo(b.right - r, b.top);
                ctx.quadraticCurveTo(b.right, b.top, b.right, b.top + r);
                ctx.lineTo(b.right, b.bottom - r);
                ctx.quadraticCurveTo(b.right, b.bottom, b.right - r, b.bottom);
                ctx.lineTo(b.left + r, b.bottom);
                ctx.quadraticCurveTo(b.left, b.bottom, b.left, b.bottom - r);
                ctx.lineTo(b.left, b.top + r);
                ctx.quadraticCurveTo(b.left, b.top, b.left + r, b.top);
                ctx.closePath();

                ctx.fillStyle = 'rgba(255, 255, 255, 0.85)';
                ctx.fill();
                ctx.strokeStyle = entry.color || '#DEDEDA';
                ctx.globalAlpha = 0.65;
                ctx.lineWidth = 1.5;
                ctx.setLineDash([6, 4]);
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.globalAlpha = 1;

                ctx.font = '700 11.5px ' + MONO_FACE;
                ctx.fillStyle = entry.color || '#666661';
                ctx.textBaseline = 'top';
                ctx.textAlign = 'left';
                ctx.fillText(entry.label.toUpperCase() + '  (' + entry.count + ')', b.left + 16, b.top + 12);
                ctx.restore();
            });
        });

        network.on('afterDrawing', renderMinimap);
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
    var searchMatchesEl = document.getElementById('search-matches');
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

    var currentDetailKey = null;
    var editingNoteId = null;

    function buildTopDependenciesHtml() {
        if (!topDependencies.length) {
            return '<p class="rel-empty">No cross-module dependencies found in this repository.</p>';
        }
        return topDependencies.slice(0, 12).map(function (dep) {
            var fromName = groupsMap[dep.fromKey] ? groupsMap[dep.fromKey].name : dep.fromKey;
            var toName = groupsMap[dep.toKey] ? groupsMap[dep.toKey].name : dep.toKey;
            var key = dep.fromKey + '→' + dep.toKey;
            return '<button type="button" class="top-dep-card" data-dep-edge="' + escapeHtml(key) + '">' +
                '<span class="top-dep-title">' + escapeHtml(fromName) + ' &rarr; ' + escapeHtml(toName) + '</span>' +
                '<span class="top-dep-meta">' + dep.total + ' ' + plural(dep.total, 'relationship') + '</span>' +
            '</button>';
        }).join('');
    }

    var emptyGuideHtml =
        '<div class="detail-empty detail-guide">' +
            '<p class="detail-empty-eyebrow">Graph guide</p>' +
            '<h2>Explore dependencies</h2>' +
            '<p class="detail-empty-copy">' +
                'Click a module card or dependency edge to inspect it. Press Enter in the search box to focus the first matching module.' +
            '</p>' +
            '<div class="top-deps-block">' +
                '<h3 class="top-deps-heading">Top dependencies</h3>' +
                '<div class="top-deps-list">' + buildTopDependenciesHtml() + '</div>' +
            '</div>' +
        '</div>';

    if (panel) panel.innerHTML = emptyGuideHtml;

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
        } catch (error) { /* fallback */ }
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
        if (!isPlainObject(parsed)) return;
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
                clean.push({ id: item.id != null ? String(item.id) : makeNoteId(), text: text, createdAt: createdAt });
            });
            if (clean.length) notesByNode[String(nodeKey)] = clean;
        });
    }

    function saveNotes() {
        try {
            window.localStorage.setItem(NOTES_KEY, JSON.stringify(notesByNode));
            storageAvailable = true;
            if (storageWarning && storageWarning.indexOf('unavailable') === -1) storageWarning = '';
            return true;
        } catch (error) {
            storageAvailable = false;
            storageWarning = 'Browser storage is unavailable. Your changes are kept for this tab only and will be lost on reload.';
            return false;
        }
    }

    function getNotes(nodeKey) { return notesByNode[String(nodeKey)] || []; }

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
            return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
        } catch (error) {
            return date.toLocaleString();
        }
    }

    function noteIsoDate(timestamp) {
        var date = new Date(timestamp);
        if (isNaN(date.getTime())) return '';
        try { return date.toISOString(); } catch (error) { return ''; }
    }

    function noteErrorEl() { return panel ? panel.querySelector('[data-note-error]') : null; }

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
        if (submit) submit.disabled = textarea.value.trim().length === 0 || textarea.value.length > 1000;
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
        if (!text) { setNoteError('Write a note before saving.'); textarea.focus(); return; }
        if (text.length > 1000) { setNoteError('Notes can be up to 1,000 characters long.'); textarea.focus(); return; }

        if (!notesByNode[nodeKey]) notesByNode[nodeKey] = [];
        var updated = false;
        if (editingNoteId) {
            var existing = findNote(nodeKey, editingNoteId);
            if (existing) { existing.text = text; existing.updatedAt = Date.now(); updated = true; }
        }
        if (!updated) notesByNode[nodeKey].push({ id: makeNoteId(), text: text, createdAt: Date.now() });

        var saved = saveNotes();
        editingNoteId = null;
        resetNoteFormState(true);
        renderNotesList(nodeKey);
        syncStorageWarning();
        notify(saved ? (updated ? 'Note updated.' : 'Note added.') : 'Browser storage is unavailable. Kept for this tab only.', saved ? 'success' : 'warning');
    }

    function confirmNoteDelete(noteId) {
        if (!panel || !currentDetailKey) return;
        var nodeKey = currentDetailKey;
        if (!findNote(nodeKey, noteId)) return;
        var options = { title: 'Delete note', message: 'Delete this note? This cannot be undone.', confirmLabel: 'Delete note', danger: true };
        var confirmFn = typeof window.cgConfirm === 'function'
            ? window.cgConfirm
            : function (s) { return Promise.resolve(window.confirm((s && s.message) || 'Delete this note?')); };

        Promise.resolve(confirmFn(options)).then(function (confirmed) {
            if (!confirmed) return;
            var list = notesByNode[nodeKey];
            if (!list) return;
            var idx = -1;
            for (var i = 0; i < list.length; i += 1) {
                if (String(list[i].id) === String(noteId)) { idx = i; break; }
            }
            if (idx === -1) return;
            list.splice(idx, 1);
            if (!list.length) delete notesByNode[nodeKey];
            if (editingNoteId && String(editingNoteId) === String(noteId)) {
                editingNoteId = null;
                if (currentDetailKey === nodeKey) resetNoteFormState(true);
            }
            var saved = saveNotes();
            if (currentDetailKey === nodeKey) { renderNotesList(nodeKey); syncStorageWarning(); }
            notify(saved ? 'Note deleted.' : 'Browser storage is unavailable.', saved ? 'success' : 'warning');
        });
    }

    // ------------------------------------------------------------------
    // Detail panel builders (light theme, single scroller)
    // ------------------------------------------------------------------

    function buildTypeBadge(node, color) {
        return '<span class="detail-type-badge" style="--node-color:' + escapeHtml(color) + '">' +
            '<span class="detail-type-dot" aria-hidden="true" style="background:' + escapeHtml(color) + '"></span>' +
            escapeHtml(node.type || 'node') +
        '</span>';
    }

    function buildFileBreadcrumb(filePath, fallbackLabel) {
        var rawPath = String(filePath || '').trim();
        if (!rawPath) return '<span class="crumb-current">' + escapeHtml(fallbackLabel || 'Source') + '</span>';
        var parts = rawPath.split('/').filter(function (part) { return part.length > 0; });
        if (!parts.length) return '<span class="crumb-current">' + escapeHtml(rawPath) + '</span>';
        return parts.map(function (part, index) {
            var isLast = index === parts.length - 1;
            return '<span' + (isLast ? ' class="crumb-current"' : '') + '>' + escapeHtml(part) + '</span>'
                + (isLast ? '' : '<span class="crumb-sep" aria-hidden="true">/</span>');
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
            if (ch === '#') { out += tokenSpan('tok-comment', line.slice(i)); break; }
            if (ch === '"' || ch === "'") {
                var triple = line.slice(i, i + 3) === ch + ch + ch;
                var end;
                if (triple) {
                    var tripleEnd = line.indexOf(ch + ch + ch, i + 3);
                    end = tripleEnd === -1 ? length : tripleEnd + 3;
                } else {
                    end = i + 1;
                    while (end < length) {
                        if (line.charAt(end) === '\\') { end += 2; continue; }
                        if (line.charAt(end) === ch) { end += 1; break; }
                        end += 1;
                    }
                }
                if (end > length) end = length;
                out += tokenSpan('tok-string', line.slice(i, end));
                i = end;
                continue;
            }
            if (ch === '@') {
                var dec = /^@[A-Za-z_][\w.]*/.exec(line.slice(i));
                if (dec) { out += tokenSpan('tok-decorator', dec[0]); i += dec[0].length; continue; }
            }
            if (ch >= '0' && ch <= '9' && !/[A-Za-z_]/.test(line.charAt(i - 1))) {
                var num = /^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(line.slice(i));
                if (num) { out += tokenSpan('tok-number', num[0]); i += num[0].length; continue; }
            }
            if (/[A-Za-z_]/.test(ch)) {
                var wordMatch = /^[A-Za-z_][A-Za-z0-9_]*/.exec(line.slice(i));
                if (wordMatch) {
                    var word = wordMatch[0];
                    var after = line.slice(i + word.length);
                    if (PY_KEYWORDS.test(word)) out += tokenSpan('tok-keyword', word);
                    else if (/^\s*\(/.test(after)) out += tokenSpan('tok-function', word);
                    else out += escapeHtml(word);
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
            var emptyTitle = node.type === 'file' ? 'No source snippet for file nodes' : 'No source snippet stored';
            var emptyMessage = node.type === 'file'
                ? 'This node represents the file ' + (filePath ? '<code>' + escapeHtml(filePath) + '</code>' : 'path') + '. Open a class, function or method node to inspect its stored AST segment.'
                : 'No AST source segment was stored for this node.';
            body = '<div class="code-empty"><strong>' + escapeHtml(emptyTitle) + '</strong><span>' + emptyMessage + '</span></div>';
        }

        return '<section class="detail-section" aria-label="Source code">' +
            '<div class="detail-section-head"><h3>Source</h3><span class="detail-count">' + (source ? 'Snippet' : 'Empty') + '</span></div>' +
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
        var head = '<div class="detail-section-head"><h3>' + escapeHtml(title) + '</h3><span class="detail-count">' + list.length + '</span></div>';
        if (!list.length) {
            return '<section class="detail-section" aria-label="' + escapeHtml(title) + '">' + head +
                '<p class="rel-empty">No ' + escapeHtml(directionLabel) + ' references found for this node.</p></section>';
        }
        var shown = list.slice(0, 60);
        var rows = shown.map(function (item) {
            var targetId = item && item.id !== undefined && item.id !== null ? String(item.id) : '';
            var targetNode = targetId ? nodesById[targetId] : null;
            var rawLabel = item && item.label != null ? item.label : (targetNode && targetNode.label != null ? targetNode.label : (targetId || 'Unknown'));
            if (!targetNode) return '<li><div class="rel-empty">' + escapeHtml(rawLabel) + ' — not present in this graph</div></li>';
            var typeText = item && item.type ? String(item.type) : 'relation';
            var typeClass = typeText.replace(/[^a-z0-9_-]/gi, '').toLowerCase() || 'relation';
            var targetFile = typeof targetNode.file === 'string' ? targetNode.file.trim() : '';
            var targetLine = targetNode.lineno !== undefined && targetNode.lineno !== null && targetNode.lineno !== '' ? String(targetNode.lineno) : '';
            var pathText = targetFile ? (targetLine ? targetFile + ':' + targetLine : targetFile) : 'File path not stored';
            return '<li><button type="button" class="rel-item" data-goto="' + escapeHtml(targetId) + '">' +
                '<span class="rel-main"><span class="rel-label">' + escapeHtml(rawLabel) + '</span><span class="rel-path">' + escapeHtml(pathText) + '</span></span>' +
                '<span class="rel-side"><span class="rel-type rel-type--' + escapeHtml(typeClass) + '">' + escapeHtml(typeText) + '</span>' +
                '<svg class="rel-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg></span>' +
            '</button></li>';
        }).join('');
        var more = list.length > shown.length ? '<li><div class="rel-empty">+ ' + (list.length - shown.length) + ' more not shown.</div></li>' : '';
        return '<section class="detail-section" aria-label="' + escapeHtml(title) + '">' + head + '<ul class="rel-list">' + rows + more + '</ul></section>';
    }

    function buildNotesSection(nodeKey) {
        return '<section class="detail-section" aria-label="Notes">' +
            '<div class="detail-section-head"><h3>Notes</h3><span class="detail-count" data-note-count>' + getNotes(nodeKey).length + '</span></div>' +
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

    function buildEdgeDetailHtml(meta) {
        var fromG = groupsMap[meta.fromGroup];
        var toG = groupsMap[meta.toGroup];
        var rows = Object.keys(meta.counts).sort(function (a, b) {
            return (EDGE_PRIORITY[b] || 0) - (EDGE_PRIORITY[a] || 0);
        }).map(function (t) {
            return '<div class="edge-breakdown-row"><span class="rel-type rel-type--' + escapeHtml(t) + '">' + escapeHtml(t) + '</span><strong>' + meta.counts[t] + '</strong></div>';
        }).join('');

        return '<header class="detail-top">' +
            '<div class="detail-type-row">' +
                '<span class="detail-type-badge" style="--node-color:#FF6B35"><span class="detail-type-dot" style="background:#FF6B35"></span>Dependency link</span>' +
                '<button type="button" class="detail-close" data-detail-close aria-label="Close details"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>' +
            '</div>' +
            '<h2 class="detail-title" tabindex="-1">' + escapeHtml(fromG ? fromG.name : meta.fromGroup) + ' &rarr; ' + escapeHtml(toG ? toG.name : meta.toGroup) + '</h2>' +
            '<p class="detail-file-path">' + meta.total + ' total cross-module ' + plural(meta.total, 'relationship') + '</p>' +
        '</header>' +
        '<section class="detail-section"><div class="detail-section-head"><h3>Breakdown by type</h3></div><div class="edge-breakdown">' + rows + '</div></section>' +
        '<section class="detail-section"><div class="detail-section-head"><h3>Modules</h3></div>' +
            '<div class="control-actions-stack">' +
                (fromG ? '<button type="button" class="btn btn-outline btn-small full-width" data-toggle-group="' + escapeHtml(fromG.key) + '">Expand ' + escapeHtml(fromG.name) + '</button>' : '') +
                (toG ? '<button type="button" class="btn btn-outline btn-small full-width" data-toggle-group="' + escapeHtml(toG.key) + '">Expand ' + escapeHtml(toG.name) + '</button>' : '') +
                '<button type="button" class="btn btn-ghost btn-small full-width" data-clear-focus="1">Clear highlight</button>' +
            '</div>' +
        '</section>';
    }

    function buildGroupDetailHtml(group) {
        var isExpanded = !!expandedGroups[group.key];
        var typeBreakdown = Object.keys(group.typeCounts).sort().map(function (t) {
            var color = TYPE_COLOR[t] || '#666661';
            return '<span class="group-type-chip"><span class="detail-type-dot" style="background:' + escapeHtml(color) + '"></span>' + escapeHtml(t) + ' <strong>' + group.typeCounts[t] + '</strong></span>';
        }).join('');

        var sampleNodes = group.nodes.slice(0, 40).map(function (n) {
            var t = String(n.type || 'node');
            return '<li><button type="button" class="rel-item" data-goto="' + escapeHtml(n.id) + '">' +
                '<span class="rel-main"><span class="rel-label">' + escapeHtml(n.label == null ? n.id : n.label) + '</span><span class="rel-path">' + escapeHtml(n.file || 'File path not stored') + '</span></span>' +
                '<span class="rel-side"><span class="rel-type rel-type--' + escapeHtml(t) + '">' + escapeHtml(t) + '</span><svg class="rel-arrow" viewBox="0 0 24 24"><path d="m9 6 6 6-6 6"/></svg></span>' +
            '</button></li>';
        }).join('');

        var more = group.nodes.length > 40 ? '<li><div class="rel-empty">+ ' + (group.nodes.length - 40) + ' more nodes inside this module.</div></li>' : '';

        return '<header class="detail-top">' +
            '<div class="detail-type-row">' +
                '<span class="detail-type-badge" style="--node-color:' + escapeHtml(group.color) + '"><span class="detail-type-dot" style="background:' + escapeHtml(group.color) + '"></span>Module</span>' +
                '<button type="button" class="detail-close" data-detail-close aria-label="Close details"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>' +
            '</div>' +
            '<h2 class="detail-title" tabindex="-1">' + escapeHtml(group.label) + '</h2>' +
            '<div class="detail-location"><button type="button" class="btn btn-primary btn-small" data-toggle-group="' + escapeHtml(group.key) + '">' + (isExpanded ? 'Collapse module' : 'Expand module') + '</button></div>' +
        '</header>' +
        '<dl class="detail-meta">' +
            '<div class="detail-meta-item detail-meta-item--stat"><dt class="detail-meta-label">Nodes</dt><dd class="detail-meta-value"><strong class="detail-stat-num">' + group.nodes.length + '</strong></dd></div>' +
            '<div class="detail-meta-item detail-meta-item--stat"><dt class="detail-meta-label">Files</dt><dd class="detail-meta-value"><strong class="detail-stat-num">' + group.fileCount + '</strong></dd></div>' +
            '<div class="detail-meta-item"><dt class="detail-meta-label">Dead code</dt><dd class="detail-meta-value">' + group.deadCount + '</dd></div>' +
            '<div class="detail-meta-item"><dt class="detail-meta-label">Cycles</dt><dd class="detail-meta-value">' + group.cycleCount + '</dd></div>' +
        '</dl>' +
        '<section class="detail-section"><div class="detail-section-head"><h3>Element types</h3></div><div class="group-type-grid">' + typeBreakdown + '</div></section>' +
        '<section class="detail-section"><div class="detail-section-head"><h3>Elements</h3><span class="detail-count">' + group.nodes.length + '</span></div><ul class="rel-list">' + sampleNodes + more + '</ul></section>';
    }

    function buildDetailHtml(node) {
        var color = TYPE_COLOR[node.type] || '#666661';
        var incoming = Array.isArray(node.incoming) ? node.incoming : [];
        var outgoing = Array.isArray(node.outgoing) ? node.outgoing : [];
        var groupKey = nodeToGroup[String(node.id)];
        var flags = '';
        if (node.dead) flags += '<span class="badge badge-warning flag-dead">Dead-code candidate</span>';
        if (node.in_cycle) flags += '<span class="badge badge-danger flag-cycle">In circular import</span>';
        var filePath = node.file ? escapeHtml(node.file) : 'No file path stored';
        var hasLine = node.lineno !== undefined && node.lineno !== null && node.lineno !== '';
        var sourceLine = hasLine ? 'Line ' + escapeHtml(node.lineno) : 'Not available';
        var lineChip = hasLine ? 'Line ' + escapeHtml(node.lineno) : 'No line';

        return '<header class="detail-top">' +
            '<div class="detail-type-row">' + buildTypeBadge(node, color) +
                '<div class="detail-head-actions"><div class="detail-flags">' + flags + '</div>' +
                '<button type="button" class="detail-close" data-detail-close aria-label="Close node details"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>' +
            '</div>' +
            '<h2 class="detail-title" tabindex="-1">' + escapeHtml(node.label == null ? node.id : node.label) + '</h2>' +
            '<div class="detail-location"><p class="detail-file-path"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h3l2 2h6A2.5 2.5 0 0 1 20 9.5v7A2.5 2.5 0 0 1 17.5 19h-11A2.5 2.5 0 0 1 4 16.5z"/></svg><span>' + filePath + '</span></p>' +
            '<span class="detail-line-chip">' + lineChip + '</span></div>' +
        '</header>' +
        '<dl class="detail-meta">' +
            '<div class="detail-meta-item detail-meta-item--stat"><dt class="detail-meta-label">Incoming</dt><dd class="detail-meta-value"><strong class="detail-stat-num">' + incoming.length + '</strong><span class="detail-stat-unit">' + plural(incoming.length, 'reference') + '</span></dd></div>' +
            '<div class="detail-meta-item detail-meta-item--stat"><dt class="detail-meta-label">Outgoing</dt><dd class="detail-meta-value"><strong class="detail-stat-num">' + outgoing.length + '</strong><span class="detail-stat-unit">' + plural(outgoing.length, 'reference') + '</span></dd></div>' +
            '<div class="detail-meta-item"><dt class="detail-meta-label">Type</dt><dd class="detail-meta-value">' + escapeHtml(node.type || 'unknown') + '</dd></div>' +
            '<div class="detail-meta-item"><dt class="detail-meta-label">Source line</dt><dd class="detail-meta-value">' + sourceLine + '</dd></div>' +
            '<div class="detail-meta-item detail-meta-item--wide"><dt class="detail-meta-label">Module / Node ID</dt><dd class="detail-meta-value detail-meta-value--mono">' + escapeHtml(groupFullPathLabel(groupKey) + ' · ' + node.id) + '</dd></div>' +
        '</dl>' +
        buildCodeSection(node) +
        buildRelationshipSection('Incoming references', 'incoming', incoming) +
        buildRelationshipSection('Outgoing references', 'outgoing', outgoing) +
        buildNotesSection(String(node.id));
    }

    // ------------------------------------------------------------------
    // Details panel open/close state
    // ------------------------------------------------------------------

    function detailIsDrawer() { return !!(detailDrawerQuery && detailDrawerQuery.matches); }
    function isDetailOpen() {
        if (!bodyEl) return false;
        return detailIsDrawer() ? bodyEl.classList.contains('detail-open') : !bodyEl.classList.contains('detail-hidden');
    }
    function syncDetailToggle() {
        if (detailToggle) detailToggle.setAttribute('aria-expanded', String(isDetailOpen()));
        if (panel) panel.setAttribute('aria-hidden', String(!isDetailOpen() && (detailIsDrawer() || bodyEl.classList.contains('detail-hidden'))));
    }
    function setDetailOpen(isOpen) {
        if (!bodyEl || !panel) return;
        if (detailIsDrawer()) { bodyEl.classList.remove('detail-hidden'); bodyEl.classList.toggle('detail-open', !!isOpen); }
        else { bodyEl.classList.remove('detail-open'); bodyEl.classList.toggle('detail-hidden', !isOpen); }
        syncDetailToggle();
    }
    function focusDetailHead() {
        if (!panel) return;
        var target = panel.querySelector('.detail-title') || panel.querySelector('[data-detail-close]');
        if (target && typeof target.focus === 'function') {
            try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); }
        }
    }
    function closeDetailPanel(restoreFocus) {
        setDetailOpen(false);
        if (restoreFocus && detailToggle && typeof detailToggle.focus === 'function') detailToggle.focus();
    }

    function renderGroupDetail(groupKey) {
        if (!panel || !groupsMap[groupKey]) return;
        activeGroupKey = groupKey;
        activeEdgeKey = null;
        currentDetailKey = null;
        editingNoteId = null;
        panel.innerHTML = buildGroupDetailHtml(groupsMap[groupKey]);
        setDetailOpen(true);
        panel.scrollTop = 0;
        panel.classList.remove('detail-enter');
        if (!reducedMotion()) void panel.offsetWidth;
        panel.classList.add('detail-enter');
    }

    function renderEdgeDetail(meta) {
        if (!panel || !meta) return;
        activeEdgeKey = meta.aggKey;
        activeGroupKey = null;
        currentDetailKey = null;
        focusedNodeId = null;
        rebuildGraphData({ fit: false });
        panel.innerHTML = buildEdgeDetailHtml(meta);
        setDetailOpen(true);
        panel.scrollTop = 0;
    }

    function renderDetail(nodeId, options) {
        if (!panel) return;
        var node = nodesById[String(nodeId)];
        if (!node) return;
        options = options || {};
        var drawerWasOpen = detailIsDrawer() && bodyEl && bodyEl.classList.contains('detail-open');
        activeGroupKey = null;
        activeEdgeKey = null;
        currentDetailKey = String(node.id);
        editingNoteId = null;
        panel.innerHTML = buildDetailHtml(node);
        renderNotesList(currentDetailKey);
        syncStorageWarning();
        resetNoteFormState(false);
        setDetailOpen(true);
        panel.scrollTop = 0;
        panel.classList.remove('detail-enter');
        if (!reducedMotion()) void panel.offsetWidth;
        panel.classList.add('detail-enter');
        var scroller = panel.querySelector('.code-scroll');
        if (scroller) scroller.scrollLeft = 0;
        if (options.focusDetail || (detailIsDrawer() && !drawerWasOpen)) focusDetailHead();
    }

    function showEmptyDetail() {
        if (!panel) return;
        activeGroupKey = null;
        activeEdgeKey = null;
        currentDetailKey = null;
        editingNoteId = null;
        panel.innerHTML = emptyGuideHtml;
        panel.classList.remove('detail-enter');
        if (detailIsDrawer() && bodyEl && bodyEl.classList.contains('detail-open')) setDetailOpen(false);
    }

    // ------------------------------------------------------------------
    // Actions: expand/collapse, search, filters, zoom, export, fullscreen
    // ------------------------------------------------------------------

    function toggleGroup(groupKey, shouldExpand) {
        if (!groupsMap[groupKey]) return;
        var nextState = shouldExpand === undefined ? !expandedGroups[groupKey] : !!shouldExpand;
        activeEdgeKey = null;
        if (nextState) expandedGroups[groupKey] = true;
        else {
            delete expandedGroups[groupKey];
            if (focusedNodeId && nodeToGroup[focusedNodeId] === groupKey) focusedNodeId = null;
        }
        rebuildGraphData({ fit: true, animate: true });
        if (activeGroupKey === groupKey) renderGroupDetail(groupKey);
    }

    function collapseAllGroups() {
        expandedGroups = Object.create(null);
        focusedNodeId = null;
        activeEdgeKey = null;
        rebuildGraphData({ fit: true, animate: true });
        showEmptyDetail();
    }

    function expandAllGroups() {
        groupKeys.forEach(function (k) { expandedGroups[k] = true; });
        activeEdgeKey = null;
        rebuildGraphData({ fit: true, animate: true });
    }

    function initLegendCounts() {
        var typeCounts = Object.create(null);
        var edgeCounts = Object.create(null);
        rawNodes.forEach(function (node) {
            var t = String(node.type || 'unknown');
            typeCounts[t] = (typeCounts[t] || 0) + 1;
        });
        rawEdges.forEach(function (edge) {
            var t = String(edge.type || 'unknown');
            edgeCounts[t] = (edgeCounts[t] || 0) + 1;
        });
        Array.prototype.forEach.call(document.querySelectorAll('[data-type-count]'), function (el) {
            setText(el, typeCounts[el.getAttribute('data-type-count')] || 0);
        });
        Array.prototype.forEach.call(document.querySelectorAll('[data-edge-count]'), function (el) {
            setText(el, edgeCounts[el.getAttribute('data-edge-count')] || 0);
        });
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
        if (changed) rebuildGraphData({ fit: false });
    }

    function renderSearchMatchesList() {
        if (!searchMatchesEl) return;
        if (!currentSearchQuery || !searchMatches.length) {
            searchMatchesEl.hidden = true;
            searchMatchesEl.innerHTML = '';
            return;
        }
        var shown = searchMatches.slice(0, 12);
        var html = shown.map(function (nid) {
            var node = nodesById[nid];
            if (!node) return '';
            var gkey = nodeToGroup[nid];
            return '<button type="button" class="search-match-item" data-search-goto="' + escapeHtml(nid) + '">' +
                '<span class="search-match-name">' + escapeHtml(node.label == null ? nid : node.label) + '</span>' +
                '<span class="search-match-meta">' + escapeHtml(groupFullPathLabel(gkey)) + (!expandedGroups[gkey] ? ' (collapsed)' : '') + '</span>' +
            '</button>';
        }).join('');
        if (searchMatches.length > shown.length) html += '<p class="control-hint">+ ' + (searchMatches.length - shown.length) + ' more matches</p>';
        searchMatchesEl.innerHTML = html;
        searchMatchesEl.hidden = false;
    }

    function updateSearch() {
        if (!searchInput) return;
        var rawQuery = searchInput.value || '';
        currentSearchQuery = rawQuery.trim().toLowerCase();
        if (searchClear) searchClear.hidden = currentSearchQuery.length === 0;
        searchMatchSet = Object.create(null);
        searchMatchGroupCounts = Object.create(null);
        searchMatches = [];

        if (!currentSearchQuery) {
            setText(searchSummary, '');
            renderSearchMatchesList();
            rebuildGraphData({ fit: false });
            return;
        }

        rawNodes.forEach(function (node) {
            var label = String(node.label == null ? node.id : node.label).toLowerCase();
            var file = String(node.file || '').toLowerCase();
            if (label.indexOf(currentSearchQuery) !== -1 || file.indexOf(currentSearchQuery) !== -1) {
                var nid = String(node.id);
                searchMatches.push(nid);
                searchMatchSet[nid] = true;
                var gk = nodeToGroup[nid];
                searchMatchGroupCounts[gk] = (searchMatchGroupCounts[gk] || 0) + 1;
            }
        });

        if (searchMatches.length) {
            var gc = Object.keys(searchMatchGroupCounts).length;
            setText(searchSummary, 'Found ' + searchMatches.length + ' ' + plural(searchMatches.length, 'node') + ' across ' + gc + ' ' + plural(gc, 'module') + '.');
        } else {
            setText(searchSummary, 'No nodes match “' + rawQuery.trim() + '”.');
        }
        renderSearchMatchesList();
        rebuildGraphData({ fit: false });
    }

    function updateZoomLevel(scale) {
        var value = typeof scale === 'number'
            ? scale
            : (network && typeof network.getScale === 'function' ? network.getScale() : 1);
        if (!isFinite(value) || value <= 0) value = 1;
        var prevLow = currentZoomScale < LABEL_ZOOM_THRESHOLD;
        var nextLow = value < LABEL_ZOOM_THRESHOLD;
        currentZoomScale = value;
        if (zoomLevelEl) zoomLevelEl.textContent = Math.round(value * 100) + '%';

        if (prevLow !== nextLow && currentRenderedNodes.length) {
            var updates = [];
            currentRenderedNodes.forEach(function (vn) {
                if (vn._kind !== 'individual') return;
                if (vn._type === 'file' || vn._type === 'class' || vn._type === 'model' || vn._type === 'view') return;
                var nid = String(vn.id);
                if (nid === focusedNodeId || (currentSearchQuery && searchMatchSet[nid])) return;
                updates.push({ id: vn.id, label: nextLow ? ' ' : vn._rawLabel });
            });
            if (updates.length) visNodes.update(updates);
        }
        renderMinimap();
    }

    function fitView(options) {
        if (!network) return;
        options = options || {};
        var animation = options.animation === undefined ? animOptions({ duration: 300 }) : options.animation;
        var fitOptions = {
            animation: animation,
            minZoomLevel: typeof options.minZoomLevel === 'number' ? options.minZoomLevel : FIT_MIN_ZOOM,
            maxZoomLevel: typeof options.maxZoomLevel === 'number' ? options.maxZoomLevel : FIT_MAX_ZOOM,
        };
        if (options.nodes && options.nodes.length) fitOptions.nodes = options.nodes;
        try { network.fit(fitOptions); } catch (e) { console.error('CodeGraph: could not fit graph view', e); }
        updateZoomLevel();
        if (animation) {
            window.setTimeout(function () { updateZoomLevel(); }, (animation.duration || 300) + 60);
        }
    }

    var refitTimer = null;
    function scheduleRefit() {
        if (!network) return;
        if (refitTimer) window.clearTimeout(refitTimer);
        refitTimer = window.setTimeout(function () { refitTimer = null; if (network) fitView({ animation: false }); }, 140);
    }

    function zoomBy(factor) {
        if (!network) return;
        var current = network.getScale();
        if (!isFinite(current) || current <= 0) current = 1;
        var next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, current * factor));
        network.moveTo({ scale: next, position: network.getViewPosition(), animation: animOptions({ duration: 120 }) });
        updateZoomLevel(next);
    }

    function exportPng() {
        var canvases = container.querySelectorAll('canvas');
        if (!canvases.length) { notify('The graph is not ready to export yet.', 'warning'); return; }
        var primary = canvases[0];
        var width = primary.width || container.clientWidth;
        var height = primary.height || container.clientHeight;
        if (!width || !height) { notify('The graph is not ready to export yet.', 'warning'); return; }
        var output = document.createElement('canvas');
        output.width = width; output.height = height;
        var ctx = output.getContext('2d');
        if (!ctx) { notify('Could not export the graph image.', 'error'); return; }
        ctx.fillStyle = '#F7F7F5';
        ctx.fillRect(0, 0, width, height);
        Array.prototype.forEach.call(canvases, function (canvas) {
            if (!canvas.width || !canvas.height) return;
            try { ctx.drawImage(canvas, 0, 0, canvas.width, canvas.height, 0, 0, width, height); } catch (e) { /* skip */ }
        });
        var scanName = page.getAttribute('data-scan-name') || 'graph';
        var filename = 'codegraph-' + (scanName.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'graph') + '.png';
        function download(url, revoke) {
            var link = document.createElement('a');
            link.href = url; link.download = filename; link.style.display = 'none';
            document.body.appendChild(link);
            try { link.click(); } catch (e) { /* noop */ }
            document.body.removeChild(link);
            if (revoke) window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        }
        if (typeof output.toBlob === 'function') {
            output.toBlob(function (blob) {
                if (!blob) { notify('Could not export the graph image.', 'error'); return; }
                download(URL.createObjectURL(blob), true);
                notify('Graph exported as PNG.', 'success');
            }, 'image/png');
        } else {
            download(output.toDataURL('image/png'), false);
            notify('Graph exported as PNG.', 'success');
        }
    }

    function toggleFullscreen() {
        var btn = document.getElementById('btn-fullscreen');
        var label = document.getElementById('fullscreen-label');
        var isFull = page.classList.toggle('is-fullscreen');
        if (btn) btn.setAttribute('aria-pressed', String(isFull));
        if (label) label.textContent = isFull ? 'Exit fullscreen' : 'Fullscreen';
        scheduleRefit();
    }

    function navigateToNode(nodeId, focusDetail) {
        if (!network) return;
        var key = String(nodeId);
        var node = nodesById[key];
        if (!node) return;
        var gkey = nodeToGroup[key];
        var didExpand = false;
        if (gkey && !expandedGroups[gkey]) { expandedGroups[gkey] = true; didExpand = true; }
        focusedNodeId = key;
        activeEdgeKey = null;
        ensureNodeTypesVisible([key]);
        closeContextMenu(false);
        closeFiltersPanel();
        rebuildGraphData({ fit: false });
        try {
            network.selectNodes([node.id]);
            network.focus(node.id, { scale: didExpand ? 0.92 : Math.max(network.getScale() || 0.9, 0.95), animation: animOptions({ duration: 360 }) });
        } catch (e) { console.error('CodeGraph: could not focus node', e); }
        renderDetail(node.id, { focusDetail: !!focusDetail });
    }

    function focusNode(nodeId) {
        navigateToNode(nodeId, false);
    }

    function highlightNodes(kind) {
        if (!network) return;
        var matches = kind === 'dead'
            ? rawNodes.filter(function (node) { return !!node.dead; })
            : rawNodes.filter(function (node) { return !!node.in_cycle; });
        if (!matches.length) {
            notify(kind === 'dead' ? 'No dead-code candidates found in this scan.' : 'No circular imports found in this scan.', 'info');
            return;
        }
        var keys = matches.map(function (node) { return String(node.id); });
        keys.forEach(function (k) { expandedGroups[nodeToGroup[k]] = true; });
        focusedNodeId = null;
        activeEdgeKey = null;
        ensureNodeTypesVisible(keys);
        rebuildGraphData({ fit: false });
        var ids = matches.map(function (node) { return node.id; });
        try { network.selectNodes(ids); } catch (e) { return; }
        fitView({ nodes: ids, animation: animOptions({ duration: 420 }), maxZoomLevel: 1.5 });
        closeFiltersPanel();
        notify('Highlighted ' + matches.length + ' ' + (kind === 'dead' ? 'dead-code candidate' : 'circular import node') + (matches.length === 1 ? '' : 's') + '.', 'info');
    }

    function resetFiltersOnly() {
        if (searchInput) searchInput.value = '';
        if (searchClear) searchClear.hidden = true;
        currentSearchQuery = '';
        searchMatches = [];
        searchMatchSet = Object.create(null);
        searchMatchGroupCounts = Object.create(null);
        densityFilter = 'all';
        var densityEl = document.getElementById('density-select');
        if (densityEl) densityEl.value = 'all';
        typeToggles.forEach(function (t) { t.checked = true; });
        edgeToggles.forEach(function (t) { t.checked = t.value !== 'contains'; });
        setText(searchSummary, '');
        renderSearchMatchesList();
        rebuildGraphData({ fit: false });
    }

    function resetGraph() {
        focusedNodeId = null;
        activeGroupKey = null;
        activeEdgeKey = null;
        layoutMode = 'layered';
        var layoutEl = document.getElementById('layout-select');
        if (layoutEl) layoutEl.value = 'layered';
        showOrphans = connectedGroupKeys.length === 0;
        resetFiltersOnly();
        expandedGroups = Object.create(null);
        if (startExpanded) groupKeys.forEach(function (k) { expandedGroups[k] = true; });
        rebuildGraphData({ fit: true, animate: true });
        showEmptyDetail();
        closeContextMenu(false);
        closeFiltersPanel();
    }

    // ------------------------------------------------------------------
    // Context menu & offcanvas filters
    // ------------------------------------------------------------------

    var contextNodeKey = null;
    var contextReturnFocus = null;
    function openContextMenu(nodeKey, clientX, clientY) {
        if (!contextMenu || !nodesById[String(nodeKey)]) return;
        contextNodeKey = String(nodeKey);
        contextReturnFocus = document.activeElement;
        contextMenu.hidden = false;
        contextMenu.style.left = Math.max(8, Math.min(clientX, (window.innerWidth || 1024) - 200)) + 'px';
        contextMenu.style.top = Math.max(8, Math.min(clientY, (window.innerHeight || 768) - 140)) + 'px';
        var firstItem = contextMenu.querySelector('.graph-context-item');
        if (firstItem) firstItem.focus();
    }
    function closeContextMenu(restoreFocus) {
        if (!contextMenu || contextMenu.hidden) { contextNodeKey = null; contextReturnFocus = null; return; }
        contextMenu.hidden = true;
        contextNodeKey = null;
        if (restoreFocus && contextReturnFocus && document.contains(contextReturnFocus)) contextReturnFocus.focus();
        contextReturnFocus = null;
    }
    function copyNodeId(node) {
        var text = String(node.id);
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(function () { notify('Node ID copied to clipboard.', 'success'); }, function () { notify('Could not copy the node ID.', 'error'); });
        }
    }

    var filtersReturnFocus = null;
    function filtersAreOffcanvas() { return window.matchMedia ? window.matchMedia('(max-width: 1179px)').matches : window.innerWidth <= 1179; }
    function closeFiltersPanel() {
        if (!bodyEl) return;
        bodyEl.classList.remove('filters-open');
        if (filtersToggle) filtersToggle.setAttribute('aria-expanded', 'false');
    }
    function openFiltersPanel() {
        if (!bodyEl) return;
        filtersReturnFocus = filtersToggle || document.activeElement;
        bodyEl.classList.add('filters-open');
        if (filtersToggle) filtersToggle.setAttribute('aria-expanded', 'true');
        if (filtersClose && filtersAreOffcanvas()) filtersClose.focus();
    }
    function closeFiltersWithFocus() {
        if (!bodyEl || !bodyEl.classList.contains('filters-open')) return;
        closeFiltersPanel();
        if (filtersReturnFocus && document.contains(filtersReturnFocus)) filtersReturnFocus.focus();
        filtersReturnFocus = null;
    }

    // ------------------------------------------------------------------
    // Event wiring
    // ------------------------------------------------------------------

    if (panel) {
        panel.addEventListener('click', function (event) {
            var closeBtn = closestWithin(event.target, '[data-detail-close]', panel);
            if (closeBtn) { event.preventDefault(); closeDetailPanel(true); return; }
            var clearBtn = closestWithin(event.target, '[data-clear-focus]', panel);
            if (clearBtn) { activeEdgeKey = null; focusedNodeId = null; rebuildGraphData({ fit: false }); showEmptyDetail(); return; }
            var depCard = closestWithin(event.target, '[data-dep-edge]', panel);
            if (depCard) {
                var key = depCard.getAttribute('data-dep-edge');
                var dep = groupEdgeAgg[key];
                if (dep) {
                    renderEdgeDetail({ fromGroup: dep.fromKey, toGroup: dep.toKey, aggKey: key, total: dep.total, counts: dep.counts });
                }
                return;
            }
            var toggleGrpBtn = closestWithin(event.target, '[data-toggle-group]', panel);
            if (toggleGrpBtn) { event.preventDefault(); toggleGroup(toggleGrpBtn.getAttribute('data-toggle-group')); return; }
            var gotoBtn = closestWithin(event.target, '[data-goto]', panel);
            if (gotoBtn) { event.preventDefault(); navigateToNode(gotoBtn.getAttribute('data-goto'), true); return; }
            var editBtn = closestWithin(event.target, '[data-note-edit]', panel);
            if (editBtn) { startEditingNote(editBtn.getAttribute('data-note-edit')); return; }
            var deleteBtn = closestWithin(event.target, '[data-note-delete]', panel);
            if (deleteBtn) { confirmNoteDelete(deleteBtn.getAttribute('data-note-delete')); return; }
            var cancelBtn = closestWithin(event.target, '[data-note-cancel]', panel);
            if (cancelBtn) cancelEditingNote();
        });
        panel.addEventListener('submit', function (event) {
            if (event.target && event.target.matches && event.target.matches('[data-note-form]')) handleNoteSubmit(event);
        });
        panel.addEventListener('input', function (event) {
            if (event.target && event.target.matches && event.target.matches('[data-note-input]')) {
                updateNoteHint();
                if (noteErrorEl() && noteErrorEl().textContent) setNoteError('');
            }
        });
    }

    if (searchMatchesEl) {
        searchMatchesEl.addEventListener('click', function (event) {
            var btn = closestWithin(event.target, '[data-search-goto]', searchMatchesEl);
            if (btn) navigateToNode(btn.getAttribute('data-search-goto'), true);
        });
    }

    if (detailToggle) {
        detailToggle.addEventListener('click', function () {
            if (isDetailOpen()) { setDetailOpen(false); return; }
            setDetailOpen(true);
        });
    }
    if (detailBackdrop) detailBackdrop.addEventListener('click', function () { closeDetailPanel(true); });

    function handleDetailViewportChange(event) {
        if (!bodyEl) return;
        bodyEl.classList.remove('detail-hidden', 'detail-open');
        syncDetailToggle();
    }
    if (detailDrawerQuery && detailDrawerQuery.addEventListener) detailDrawerQuery.addEventListener('change', handleDetailViewportChange);
    if (bodyEl) { bodyEl.classList.remove('detail-open', 'detail-hidden'); syncDetailToggle(); }

    if (searchInput) {
        searchInput.addEventListener('input', updateSearch);
        searchInput.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && searchInput.value) { event.preventDefault(); event.stopPropagation(); searchInput.value = ''; updateSearch(); }
            else if (event.key === 'Enter' && searchMatches.length) { event.preventDefault(); navigateToNode(searchMatches[0], true); }
        });
    }
    if (searchClear) searchClear.addEventListener('click', function () { if (searchInput) { searchInput.value = ''; updateSearch(); searchInput.focus(); } });

    typeToggles.forEach(function (t) { t.addEventListener('change', function () { rebuildGraphData({ fit: false }); }); });
    edgeToggles.forEach(function (t) { t.addEventListener('change', function () { rebuildGraphData({ fit: false }); }); });

    var layoutSelect = document.getElementById('layout-select');
    if (layoutSelect) layoutSelect.addEventListener('change', function () {
        layoutMode = layoutSelect.value || 'layered';
        rebuildGraphData({ fit: true, animate: true });
    });
    var densitySelect = document.getElementById('density-select');
    if (densitySelect) densitySelect.addEventListener('change', function () {
        densityFilter = densitySelect.value || 'all';
        rebuildGraphData({ fit: false });
    });
    var orphanBtn = document.getElementById('btn-toggle-orphans');
    if (orphanBtn) orphanBtn.addEventListener('click', function () {
        showOrphans = !showOrphans;
        rebuildGraphData({ fit: true, animate: true });
    });

    Array.prototype.forEach.call(document.querySelectorAll('[data-graph-highlight]'), function (btn) {
        btn.addEventListener('click', function () { highlightNodes(btn.getAttribute('data-graph-highlight')); });
    });
    var hd = document.getElementById('btn-highlight-dead'); if (hd) hd.addEventListener('click', function () { highlightNodes('dead'); });
    var hc = document.getElementById('btn-highlight-cycles'); if (hc) hc.addEventListener('click', function () { highlightNodes('cycles'); });
    var rf = document.getElementById('btn-reset-filters'); if (rf) rf.addEventListener('click', resetFiltersOnly);

    var ov = document.getElementById('btn-view-overview'); if (ov) ov.addEventListener('click', collapseAllGroups);
    var ea = document.getElementById('btn-expand-all'); if (ea) ea.addEventListener('click', expandAllGroups);
    var ca = document.getElementById('btn-collapse-all'); if (ca) ca.addEventListener('click', collapseAllGroups);

    var zi = document.getElementById('btn-zoom-in'); if (zi) zi.addEventListener('click', function () { zoomBy(1.25); });
    var zo = document.getElementById('btn-zoom-out'); if (zo) zo.addEventListener('click', function () { zoomBy(1 / 1.25); });
    var rzi = document.getElementById('rail-zoom-in'); if (rzi) rzi.addEventListener('click', function () { zoomBy(1.25); });
    var rzo = document.getElementById('rail-zoom-out'); if (rzo) rzo.addEventListener('click', function () { zoomBy(1 / 1.25); });
    var rft = document.getElementById('rail-fit'); if (rft) rft.addEventListener('click', function () { fitView(); });
    var fb = document.getElementById('btn-fit'); if (fb) fb.addEventListener('click', function () { fitView(); });
    var fs = document.getElementById('btn-fullscreen'); if (fs) fs.addEventListener('click', toggleFullscreen);
    var eb = document.getElementById('btn-export'); if (eb) eb.addEventListener('click', exportPng);
    var rb = document.getElementById('btn-reset'); if (rb) rb.addEventListener('click', resetGraph);

    if (filtersToggle) filtersToggle.addEventListener('click', function () { if (bodyEl && bodyEl.classList.contains('filters-open')) closeFiltersWithFocus(); else openFiltersPanel(); });
    if (filtersClose) filtersClose.addEventListener('click', closeFiltersWithFocus);
    if (filtersBackdrop) filtersBackdrop.addEventListener('click', closeFiltersWithFocus);

    window.addEventListener('resize', function () { if (!filtersAreOffcanvas()) closeFiltersPanel(); scheduleRefit(); });
    if (typeof window.ResizeObserver === 'function') {
        try { new window.ResizeObserver(scheduleRefit).observe(container); } catch (e) { /* noop */ }
    }

    container.addEventListener('contextmenu', function (event) {
        if (!network) return;
        var rect = container.getBoundingClientRect();
        var nodeId = null;
        try { nodeId = network.getNodeAt({ x: event.clientX - rect.left, y: event.clientY - rect.top }); } catch (e) { nodeId = null; }
        if (nodeId == null || isGroupId(String(nodeId)) || !nodesById[String(nodeId)]) { closeContextMenu(false); return; }
        event.preventDefault();
        closeContextMenu(false);
        openContextMenu(String(nodeId), event.clientX, event.clientY);
    });

    if (contextMenu) {
        contextMenu.addEventListener('click', function (event) {
            var item = closestWithin(event.target, '[data-context-action]', contextMenu);
            if (!item || !contextNodeKey || !nodesById[contextNodeKey]) { closeContextMenu(false); return; }
            var action = item.getAttribute('data-context-action');
            var key = contextNodeKey;
            var node = nodesById[key];
            closeContextMenu(false);
            if (action === 'inspect') navigateToNode(key, true);
            else if (action === 'focus') focusNode(key);
            else if (action === 'copy') copyNodeId(node);
        });
        contextMenu.addEventListener('keydown', function (event) {
            var items = Array.prototype.slice.call(contextMenu.querySelectorAll('.graph-context-item'));
            if (!items.length) return;
            if (event.key === 'Escape') { event.preventDefault(); closeContextMenu(true); return; }
            if (event.key === 'Tab') { closeContextMenu(false); return; }
            var idx = items.indexOf(document.activeElement);
            if (event.key === 'ArrowDown') { event.preventDefault(); items[(idx + 1 + items.length) % items.length].focus(); }
            else if (event.key === 'ArrowUp') { event.preventDefault(); items[(idx - 1 + items.length) % items.length].focus(); }
        });
    }

    document.addEventListener('click', function (event) {
        if (contextMenu && !contextMenu.hidden && !contextMenu.contains(event.target)) closeContextMenu(false);
    });

    document.addEventListener('keydown', function (event) {
        if (event.key !== 'Escape') return;
        if (contextMenu && !contextMenu.hidden) { event.preventDefault(); closeContextMenu(true); return; }
        if (page.classList.contains('is-fullscreen')) { event.preventDefault(); toggleFullscreen(); return; }
        if (bodyEl && bodyEl.classList.contains('filters-open')) { event.preventDefault(); closeFiltersWithFocus(); return; }
        if (bodyEl && detailIsDrawer() && bodyEl.classList.contains('detail-open')) { event.preventDefault(); closeDetailPanel(true); }
    });

    network.on('click', function (params) {
        closeContextMenu(false);
        if (params && params.nodes && params.nodes.length) {
            var clickedId = String(params.nodes[0]);
            if (isGroupId(clickedId)) {
                var gkey = groupKeyFromId(clickedId);
                toggleGroup(gkey, true);
                renderGroupDetail(gkey);
                return;
            }
            focusedNodeId = clickedId;
            activeEdgeKey = null;
            rebuildGraphData({ fit: false });
            try { network.selectNodes([params.nodes[0]]); } catch (e) { /* noop */ }
            renderDetail(params.nodes[0]);
        } else if (params && params.edges && params.edges.length === 1) {
            var meta = currentEdgeMetaMap[String(params.edges[0])];
            if (meta) {
                renderEdgeDetail(meta);
                return;
            }
            showEmptyDetail();
        } else {
            if (focusedNodeId || activeEdgeKey) {
                focusedNodeId = null;
                activeEdgeKey = null;
                rebuildGraphData({ fit: false });
            }
            showEmptyDetail();
        }
    });

    network.on('zoom', function () { closeContextMenu(false); updateZoomLevel(); });
    network.on('dragStart', function () { closeContextMenu(false); });

    // Initial render
    initLegendCounts();
    rebuildGraphData({ fit: true, animate: false });
    if (typeof window.requestAnimationFrame === 'function') {
        window.requestAnimationFrame(function () { fitView({ animation: false }); });
    }
})();
