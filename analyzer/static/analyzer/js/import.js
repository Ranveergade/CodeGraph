(function () {
    const form = document.querySelector('[data-github-import-form]');
    if (!form) return;

    const submitButton = form.querySelector('[data-github-import-submit]');
    const statusEl = form.querySelector('[data-github-import-status]');
    const defaultButtonLabel = submitButton ? submitButton.textContent : '';
    let submitting = false;

    function setLoading(isLoading) {
        if (!submitButton) return;

        if (isLoading) {
            submitting = true;
            submitButton.disabled = true;
            submitButton.classList.add('is-loading');
            submitButton.textContent =
                form.dataset.loadingText || 'Importing from GitHub...';
            form.classList.add('is-loading');
            form.setAttribute('aria-busy', 'true');

            if (statusEl) {
                statusEl.textContent =
                    'Downloading and analyzing the repository. This may take a moment.';
                statusEl.classList.add('is-active');
            }
            return;
        }

        submitting = false;
        submitButton.disabled = false;
        submitButton.classList.remove('is-loading');
        submitButton.textContent = defaultButtonLabel;
        form.classList.remove('is-loading');
        form.removeAttribute('aria-busy');

        if (statusEl) {
            statusEl.textContent = '';
            statusEl.classList.remove('is-active');
        }
    }

    form.addEventListener('submit', function (event) {
        if (submitting) {
            event.preventDefault();
            return;
        }

        if (typeof form.checkValidity === 'function' && !form.checkValidity()) {
            return;
        }

        setLoading(true);
    });

    // Restore the form if the page is revisited from the browser back/forward cache.
    window.addEventListener('pageshow', function (event) {
        if (event.persisted) {
            setLoading(false);
        }
    });
})();
