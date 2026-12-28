(function () {
    'use strict';

    /* ---------------------------------------------------------------------
       Shared confirmation dialog and toast notifications.
       Used by destructive forms, graph notes and other workspace actions.
       --------------------------------------------------------------------- */

    var dialog = null;
    var activeConfirm = null;

    function ensureDialog() {
        if (dialog && dialog.isConnected) return dialog;

        dialog = document.createElement('dialog');
        dialog.className = 'cg-modal cg-confirm-modal';
        dialog.id = 'cg-confirm-dialog';
        dialog.setAttribute('aria-labelledby', 'cg-confirm-title');
        dialog.setAttribute('aria-describedby', 'cg-confirm-message');
        dialog.innerHTML =
            '<div class="cg-modal-body">' +
                '<span class="cg-modal-icon" aria-hidden="true">' +
                    '<svg viewBox="0 0 24 24">' +
                        '<path d="M12 8v5"/>' +
                        '<path d="M12 16h.01"/>' +
                        '<path d="M10.3 4.6 3.4 17a2 2 0 0 0 1.7 3h13.8a2 2 0 0 0 1.7-3L13.7 4.6a2 2 0 0 0-3.4 0z"/>' +
                    '</svg>' +
                '</span>' +
                '<h2 id="cg-confirm-title"></h2>' +
                '<p id="cg-confirm-message"></p>' +
            '</div>' +
            '<div class="cg-modal-actions">' +
                '<button type="button" class="btn btn-secondary" data-confirm-cancel>Cancel</button>' +
                '<button type="button" class="btn btn-danger" data-confirm-accept>Confirm</button>' +
            '</div>';

        document.body.appendChild(dialog);

        dialog.querySelector('[data-confirm-cancel]').addEventListener('click', function () {
            finishConfirm(false);
        });
        dialog.querySelector('[data-confirm-accept]').addEventListener('click', function () {
            finishConfirm(true);
        });
        dialog.addEventListener('cancel', function (event) {
            event.preventDefault();
            finishConfirm(false);
        });
        dialog.addEventListener('click', function (event) {
            if (event.target === dialog) finishConfirm(false);
        });
        dialog.addEventListener('close', function () {
            if (activeConfirm) finishConfirm(false);
        });

        return dialog;
    }

    function finishConfirm(result) {
        if (!activeConfirm) return;
        var pending = activeConfirm;
        activeConfirm = null;
        if (dialog && dialog.open) dialog.close();
        if (pending.lastFocused && typeof pending.lastFocused.focus === 'function') {
            pending.lastFocused.focus();
        }
        pending.resolve(result);
    }

    function openConfirm(options) {
        var settings = options || {};
        var title = settings.title || 'Confirm action';
        var message = settings.message || 'Are you sure you want to continue?';
        var confirmLabel = settings.confirmLabel || 'Confirm';
        var danger = settings.danger !== false;

        if (typeof HTMLDialogElement === 'undefined' || !dialogSupport()) {
            return Promise.resolve(window.confirm(message));
        }

        ensureDialog();
        if (dialog.open) {
            finishConfirm(false);
        }

        dialog.querySelector('#cg-confirm-title').textContent = title;
        dialog.querySelector('#cg-confirm-message').textContent = message;

        var acceptButton = dialog.querySelector('[data-confirm-accept]');
        acceptButton.textContent = confirmLabel;
        acceptButton.className = danger ? 'btn btn-danger' : 'btn btn-primary';

        return new Promise(function (resolve) {
            activeConfirm = {
                resolve: resolve,
                lastFocused: document.activeElement,
            };

            try {
                dialog.showModal();
            } catch (error) {
                activeConfirm = null;
                resolve(window.confirm(message));
                return;
            }

            // Destructive dialogs focus Cancel first to avoid accidental confirmation.
            var cancelButton = dialog.querySelector('[data-confirm-cancel]');
            if (cancelButton) cancelButton.focus();
        });
    }

    function dialogSupport() {
        var probe = document.createElement('dialog');
        return typeof probe.showModal === 'function';
    }

    function confirmForm(event, form) {
        if (!form) return true;
        if (form.dataset.cgConfirmed === '1') {
            delete form.dataset.cgConfirmed;
            return true;
        }

        if (event) event.preventDefault();
        if (form.dataset.cgSubmitting === '1') return false;
        form.dataset.cgSubmitting = '1';

        openConfirm({
            title: form.dataset.confirmTitle || 'Confirm action',
            message: form.dataset.confirmMessage || form.dataset.confirm || 'Are you sure you want to continue?',
            confirmLabel: form.dataset.confirmLabel || 'Confirm',
            danger: true,
        }).then(function (confirmed) {
            delete form.dataset.cgSubmitting;
            if (!confirmed) return;
            form.dataset.cgConfirmed = '1';
            if (typeof form.requestSubmit === 'function') {
                form.requestSubmit();
            } else {
                form.submit();
            }
        });

        return false;
    }

    function ensureToastRegion() {
        var region = document.querySelector('.cg-toast-region');
        if (region) return region;
        region = document.createElement('div');
        region.className = 'cg-toast-region';
        region.setAttribute('aria-live', 'polite');
        region.setAttribute('aria-atomic', 'false');
        document.body.appendChild(region);
        return region;
    }

    function toast(message, type) {
        var text = String(message == null ? '' : message);
        if (!text) return null;

        var region = ensureToastRegion();
        var item = document.createElement('div');
        item.className = 'cg-toast cg-toast--' + (type || 'info');
        item.setAttribute('role', 'status');

        var label = document.createElement('span');
        label.textContent = text;
        item.appendChild(label);
        region.appendChild(item);

        window.setTimeout(function () {
            if (item.parentNode) item.parentNode.removeChild(item);
        }, 3600);

        return item;
    }

    window.cgConfirm = openConfirm;
    window.cgConfirmForm = confirmForm;
    window.cgToast = toast;

    // CSP-safe replacement for inline onsubmit handlers on destructive forms.
    document.addEventListener('submit', function (event) {
        var form = event.target;
        if (!form || !form.matches || !form.matches('form[data-confirm]')) return;
        if (form.dataset.cgSubmitting === '1') {
            event.preventDefault();
            return;
        }
        if (form.dataset.cgConfirmed === '1') {
            delete form.dataset.cgConfirmed;
            return;
        }
        confirmForm(event, form);
    });
})();
