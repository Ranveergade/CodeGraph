(function () {
    'use strict';

    const docEl = document.documentElement;
    const reducedQuery = window.matchMedia
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : null;
    const desktopQuery = window.matchMedia
        ? window.matchMedia('(min-width: 901px)')
        : null;

    function prefersReducedMotion() {
        return Boolean(reducedQuery && reducedQuery.matches);
    }

    function isDesktop() {
        return !desktopQuery || desktopQuery.matches;
    }

    /* ---------------------------------------------------------------------
       Mobile navigation
       --------------------------------------------------------------------- */

    const navToggle = document.querySelector('[data-nav-toggle]');
    const siteNav = document.getElementById('site-nav');

    if (navToggle && siteNav) {
        function setNavOpen(isOpen) {
            navToggle.setAttribute('aria-expanded', String(isOpen));
            siteNav.classList.toggle('is-open', isOpen);
            docEl.classList.toggle('nav-open', isOpen);
        }

        navToggle.addEventListener('click', function () {
            setNavOpen(navToggle.getAttribute('aria-expanded') !== 'true');
        });

        siteNav.querySelectorAll('a').forEach(function (link) {
            link.addEventListener('click', function () {
                if (navToggle.getAttribute('aria-expanded') === 'true') {
                    setNavOpen(false);
                }
            });
        });

        document.addEventListener('keydown', function (event) {
            if (
                event.key === 'Escape' &&
                navToggle.getAttribute('aria-expanded') === 'true'
            ) {
                setNavOpen(false);
                navToggle.focus();
            }
        });

        document.addEventListener('click', function (event) {
            if (
                navToggle.getAttribute('aria-expanded') === 'true' &&
                !siteNav.contains(event.target) &&
                !navToggle.contains(event.target)
            ) {
                setNavOpen(false);
            }
        });
    }

    /* ---------------------------------------------------------------------
       Header border on scroll
       --------------------------------------------------------------------- */

    const header = document.querySelector('[data-site-header]');
    if (header) {
        function syncHeader() {
            header.classList.toggle('is-scrolled', window.scrollY > 8);
        }
        syncHeader();
        window.addEventListener('scroll', syncHeader, { passive: true });
    }

    /* ---------------------------------------------------------------------
       Section reveal (content stays visible without JS or with reduced motion)
       --------------------------------------------------------------------- */

    const revealItems = document.querySelectorAll('[data-reveal]');
    if (revealItems.length) {
        if (prefersReducedMotion() || !('IntersectionObserver' in window)) {
            revealItems.forEach(function (item) {
                item.classList.add('is-visible');
            });
        } else {
            docEl.classList.add('reveal-ready');
            const revealObserver = new IntersectionObserver(
                function (entries, observer) {
                    entries.forEach(function (entry) {
                        if (entry.isIntersecting) {
                            entry.target.classList.add('is-visible');
                            observer.unobserve(entry.target);
                        }
                    });
                },
                { threshold: 0.12, rootMargin: '0px 0px -32px 0px' }
            );
            revealItems.forEach(function (item) {
                revealObserver.observe(item);
            });
        }
    }

    /* ---------------------------------------------------------------------
       Story points — independent scroll progress for the seven explanatory
       visuals. Each point receives a single --sp custom property (0..1).
       CSS defaults to var(--sp, 1), so no-JS and reduced-motion views keep
       the complete static composition.
       --------------------------------------------------------------------- */

    const storyPoints = Array.prototype.slice.call(
        document.querySelectorAll('[data-story-point]')
    );
    const pointVisuals = storyPoints.map(function (point) {
        return point.querySelector('[data-point-visual]') || point;
    });

    if (storyPoints.length) {
        const pointState = storyPoints.map(function () {
            return { current: 0, target: 0 };
        });
        let pointsEnabled = false;
        let pointsRaf = 0;
        let pointsLastTime = 0;

        function clampPoint(value, min, max) {
            return Math.min(max, Math.max(min, value));
        }

        function updatePointTargets() {
            const viewportHeight = window.innerHeight || docEl.clientHeight || 1;
            const start = viewportHeight * 0.94;
            const end = viewportHeight * 0.46;
            const span = Math.max(start - end, 1);

            pointState.forEach(function (state, index) {
                // Read live geometry so any earlier layout shift (central story
                // activation, font swap, responsive resize) cannot leave stale
                // offsets cached for the seven visuals.
                const rect = pointVisuals[index].getBoundingClientRect();
                const center = rect.top + rect.height / 2;
                state.target = clampPoint((start - center) / span, 0, 1);
            });
        }

        function applyPoints() {
            storyPoints.forEach(function (point, index) {
                const value = Math.round(pointState[index].current * 1000) / 1000;
                point.style.setProperty('--sp', value.toFixed(3));
            });
        }

        function pointsFrame(timestamp) {
            pointsRaf = 0;
            if (!pointsEnabled) return;

            const dt = pointsLastTime
                ? Math.min((timestamp - pointsLastTime) / 1000, 0.05)
                : 0.016;
            pointsLastTime = timestamp;
            const factor = 1 - Math.exp(-dt * 16);

            updatePointTargets();

            let moving = false;
            pointState.forEach(function (state) {
                const diff = state.target - state.current;
                if (Math.abs(diff) > 0.001) {
                    state.current += diff * factor;
                    moving = true;
                } else {
                    state.current = state.target;
                }
            });

            applyPoints();

            if (moving) {
                pointsRaf = window.requestAnimationFrame(pointsFrame);
            } else {
                pointsLastTime = 0;
            }
        }

        function requestPointsFrame() {
            if (!pointsEnabled || pointsRaf) return;
            pointsRaf = window.requestAnimationFrame(pointsFrame);
        }

        function enablePoints() {
            if (pointsEnabled) return;
            pointsEnabled = true;
            docEl.classList.add('points-ready');
            updatePointTargets();
            pointState.forEach(function (state) {
                state.current = state.target;
            });
            applyPoints();
        }

        function disablePoints() {
            pointsEnabled = false;
            if (pointsRaf) {
                window.cancelAnimationFrame(pointsRaf);
                pointsRaf = 0;
            }
            pointsLastTime = 0;
            docEl.classList.remove('points-ready');
            storyPoints.forEach(function (point) {
                point.style.removeProperty('--sp');
            });
            pointState.forEach(function (state) {
                state.current = 0;
                state.target = 0;
            });
        }

        function onPointResize() {
            if (!pointsEnabled) return;
            requestPointsFrame();
        }

        function syncPointsMode() {
            if (prefersReducedMotion()) {
                disablePoints();
            } else {
                enablePoints();
            }
        }

        window.addEventListener('scroll', requestPointsFrame, { passive: true });
        window.addEventListener('resize', onPointResize, { passive: true });
        window.addEventListener('load', onPointResize, { passive: true });

        if (reducedQuery) {
            if (typeof reducedQuery.addEventListener === 'function') {
                reducedQuery.addEventListener('change', syncPointsMode);
            } else if (typeof reducedQuery.addListener === 'function') {
                reducedQuery.addListener(syncPointsMode);
            }
        }

        syncPointsMode();
    }

    /* ---------------------------------------------------------------------
       Folder-to-graph scroll story
       --------------------------------------------------------------------- */

    const track = document.querySelector('[data-story-track]');
    const stage = document.querySelector('[data-story-stage]');
    const steps = track
        ? Array.prototype.slice.call(
              track.querySelectorAll('[data-story-step]')
          )
        : [];

    if (!track || !stage || !steps.length) return;

    const sceneLabel = stage.querySelector('[data-stage-scene]');
    const titleLabel = stage.querySelector('[data-stage-title]');
    let enabled = false;
    let ticking = false;
    let activeIndex = -1;

    function clamp(value, min, max) {
        return Math.min(max, Math.max(min, value));
    }

    function smooth(value) {
        const t = clamp(value, 0, 1);
        return t * t * (3 - 2 * t);
    }

    function setStageVar(name, value) {
        stage.style.setProperty(name, String(Math.round(clamp(value, 0, 1) * 1000) / 1000));
    }

    function setActiveStep(index) {
        if (index !== activeIndex) {
            activeIndex = index;
            steps.forEach(function (step, i) {
                step.classList.toggle('is-active', i === index);
            });
        }
        const current = steps[index];
        if (!current) return;
        if (sceneLabel) {
            const sceneNumber = current.getAttribute('data-scene') || '2';
            sceneLabel.textContent = 'Scene ' + sceneNumber.padStart(2, '0');
        }
        if (titleLabel) {
            titleLabel.textContent =
                current.getAttribute('data-scene-title') || '';
        }
    }

    function update() {
        if (!enabled) return;

        const viewportHeight = window.innerHeight || docEl.clientHeight;
        const anchor = viewportHeight * 0.52;
        const progress = [];
        let closestIndex = 0;
        let closestDistance = Infinity;

        steps.forEach(function (step, index) {
            const rect = step.getBoundingClientRect();
            const center = rect.top + rect.height / 2;
            const distance = Math.abs(center - anchor);
            if (distance < closestDistance) {
                closestDistance = distance;
                closestIndex = index;
            }
            const span = Math.max(rect.height * 0.5, 1);
            progress.push(clamp((anchor - rect.top) / span, 0, 1));
        });

        const p = progress;
        const open = smooth(clamp(p[0] / 0.55, 0, 1));
        const emerge = smooth(clamp((p[0] - 0.22) / 0.78, 0, 1));

        const structureIn = smooth(clamp((p[1] - 0.02) / 0.3, 0, 1));
        const structureOut = 1 - smooth(clamp((p[2] - 0.02) / 0.22, 0, 1));
        const oStructure = structureIn * structureOut;

        const folderOut = 1 - structureIn;
        const relIn = smooth(clamp((p[2] - 0.02) / 0.22, 0, 1));
        const relOut = 1 - smooth(clamp((p[3] - 0.02) / 0.22, 0, 1));
        const oRelations = relIn * relOut;
        const relationsDraw = smooth(clamp((p[2] - 0.12) / 0.68, 0, 1));

        const graphIn = smooth(clamp((p[3] - 0.12) / 0.28, 0, 1));
        const graphOut = 1 - smooth(clamp((p[5] - 0.02) / 0.24, 0, 1));
        const oGraph = graphIn * graphOut;
        const graphEdges = smooth(clamp((p[3] - 0.26) / 0.64, 0, 1));
        const findings = smooth(clamp((p[4] - 0.04) / 0.34, 0, 1));

        const importIn = smooth(clamp((p[5] - 0.04) / 0.28, 0, 1));

        setStageVar('--p-open', open);
        setStageVar('--p-emerge', emerge);
        setStageVar('--p-structure', p[1]);
        setStageVar('--p-relations-draw', relationsDraw);
        setStageVar('--p-graph-edges', graphEdges);
        setStageVar('--p-findings', findings);
        setStageVar('--p-import', p[5]);
        setStageVar('--o-folder', folderOut);
        setStageVar('--o-structure', oStructure);
        setStageVar('--o-relations', oRelations);
        setStageVar('--o-graph', oGraph);
        setStageVar('--o-import', importIn);

        setActiveStep(closestIndex);
    }

    function scheduleUpdate() {
        if (!enabled || ticking) return;
        ticking = true;
        window.requestAnimationFrame(function () {
            ticking = false;
            update();
        });
    }

    function enableStory() {
        if (enabled) return;
        enabled = true;
        docEl.classList.add('story-ready');
        activeIndex = -1;
        window.requestAnimationFrame(update);
    }

    function disableStory() {
        if (!enabled) return;
        enabled = false;
        ticking = false;
        docEl.classList.remove('story-ready');
        steps.forEach(function (step) {
            step.classList.remove('is-active');
        });
        activeIndex = -1;
        [
            '--p-open',
            '--p-emerge',
            '--p-structure',
            '--p-relations-draw',
            '--p-graph-edges',
            '--p-findings',
            '--p-import',
            '--o-folder',
            '--o-structure',
            '--o-relations',
            '--o-graph',
            '--o-import',
        ].forEach(function (name) {
            stage.style.removeProperty(name);
        });
    }

    function syncStoryMode() {
        const shouldEnable = !prefersReducedMotion() && isDesktop();
        if (shouldEnable) {
            enableStory();
            scheduleUpdate();
        } else {
            disableStory();
        }
    }

    window.addEventListener('scroll', scheduleUpdate, { passive: true });
    window.addEventListener('resize', scheduleUpdate, { passive: true });

    function onMediaChange() {
        syncStoryMode();
    }

    if (reducedQuery) {
        if (typeof reducedQuery.addEventListener === 'function') {
            reducedQuery.addEventListener('change', onMediaChange);
        } else if (typeof reducedQuery.addListener === 'function') {
            reducedQuery.addListener(onMediaChange);
        }
    }
    if (desktopQuery) {
        if (typeof desktopQuery.addEventListener === 'function') {
            desktopQuery.addEventListener('change', onMediaChange);
        } else if (typeof desktopQuery.addListener === 'function') {
            desktopQuery.addListener(onMediaChange);
        }
    }

    syncStoryMode();
})();
