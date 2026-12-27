(function () {
    'use strict';

    var form = document.querySelector('[data-upload-form]');
    if (!form) return;

    var field = form.querySelector('[data-upload-field]');
    var dropzone = form.querySelector('[data-upload-dropzone]');
    var input = form.querySelector('[data-upload-input]');
    var fileCard = form.querySelector('[data-upload-file]');
    var fileNameEl = form.querySelector('[data-upload-file-name]');
    var fileSizeEl = form.querySelector('[data-upload-file-size]');
    var changeButton = form.querySelector('[data-upload-change]');
    var removeButton = form.querySelector('[data-upload-remove]');
    var errorEl = form.querySelector('[data-upload-error]');
    var submitButton = form.querySelector('[data-upload-submit]');

    if (!field || !dropzone || !input) return;

    var maxBytes = parseInt(form.dataset.maxBytes, 10);
    if (!isFinite(maxBytes) || maxBytes <= 0) maxBytes = 0;

    var defaultButtonLabel = submitButton ? submitButton.textContent.trim() : '';
    var submitting = false;

    function formatBytes(bytes) {
        if (!bytes) return '0 B';
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(bytes >= 10240 ? 0 : 1) + ' KB';
        if (bytes < 1024 * 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
        return (bytes / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
    }

    function showError(message) {
        if (!errorEl) return;
        errorEl.textContent = message || '';
    }

    function markInvalid() {
        dropzone.classList.add('is-invalid');
        input.setAttribute('aria-invalid', 'true');
    }

    function clearInvalid() {
        dropzone.classList.remove('is-invalid');
        input.removeAttribute('aria-invalid');
        showError('');
    }

    function validateFile(file) {
        if (!file) return 'Please choose a .zip file to upload.';
        if (!/\.zip$/i.test(file.name || '')) {
            return 'Only .zip files are supported.';
        }
        if (maxBytes && file.size > maxBytes) {
            return 'That zip file is too large to upload. The maximum size is ' + formatBytes(maxBytes) + '.';
        }
        return '';
    }

    function hideSelection() {
        field.classList.remove('has-file');
        if (fileCard) fileCard.hidden = true;
        if (fileNameEl) fileNameEl.textContent = '';
        if (fileSizeEl) fileSizeEl.textContent = '';
    }

    function showSelection(file) {
        field.classList.add('has-file');
        if (fileCard) fileCard.hidden = false;
        if (fileNameEl) fileNameEl.textContent = file.name;
        if (fileSizeEl) {
            fileSizeEl.textContent = formatBytes(file.size) + ' · ZIP archive';
        }
    }

    function clearSelection() {
        input.value = '';
        hideSelection();
        dropzone.classList.remove('is-invalid');
        input.removeAttribute('aria-invalid');
    }

    function applyFile(file, fromInput) {
        clearInvalid();

        if (!file) {
            hideSelection();
            return false;
        }

        var problem = validateFile(file);
        if (problem) {
            clearSelection();
            markInvalid();
            showError(problem);
            return false;
        }

        if (!fromInput) {
            try {
                var transfer = new DataTransfer();
                transfer.items.add(file);
                input.files = transfer.files;
            } catch (error) {
                console.error('CodeGraph: could not attach dropped file', error);
                clearSelection();
                markInvalid();
                showError('That file could not be attached. Use Change to choose it from your device.');
                return false;
            }
        }

        showSelection(file);
        return true;
    }

    function setLoading(isLoading) {
        if (!submitButton) return;
        submitting = isLoading;
        if (isLoading) {
            submitButton.disabled = true;
            submitButton.classList.add('is-loading');
            submitButton.textContent = form.dataset.loadingText || 'Uploading & analyzing...';
            form.classList.add('is-loading');
            form.setAttribute('aria-busy', 'true');
        } else {
            submitButton.disabled = false;
            submitButton.classList.remove('is-loading');
            submitButton.textContent = defaultButtonLabel;
            form.classList.remove('is-loading');
            form.removeAttribute('aria-busy');
        }
    }

    input.addEventListener('change', function () {
        var file = input.files && input.files[0];
        if (file) {
            applyFile(file, true);
        } else {
            clearInvalid();
            hideSelection();
        }
    });

    dropzone.addEventListener('dragenter', function (event) {
        event.preventDefault();
        dropzone.classList.add('is-dragover');
        if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
    });

    dropzone.addEventListener('dragover', function (event) {
        event.preventDefault();
        dropzone.classList.add('is-dragover');
        if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
    });

    dropzone.addEventListener('dragleave', function (event) {
        if (!dropzone.contains(event.relatedTarget)) {
            dropzone.classList.remove('is-dragover');
        }
    });

    dropzone.addEventListener('drop', function (event) {
        event.preventDefault();
        event.stopPropagation();
        dropzone.classList.remove('is-dragover');
        var files = event.dataTransfer && event.dataTransfer.files;
        if (!files || !files.length) return;
        if (files.length > 1) {
            clearSelection();
            markInvalid();
            showError('Choose one ZIP file at a time.');
            return;
        }
        applyFile(files[0], false);
    });

    // Prevent the browser from navigating away when a file is dropped just outside the zone.
    ['dragover', 'drop'].forEach(function (type) {
        window.addEventListener(type, function (event) {
            if (event.dataTransfer && Array.prototype.indexOf.call(event.dataTransfer.types || [], 'Files') !== -1) {
                event.preventDefault();
            }
        });
    });

    if (changeButton) {
        changeButton.addEventListener('click', function () {
            input.click();
        });
    }

    if (removeButton) {
        removeButton.addEventListener('click', function () {
            clearSelection();
            clearInvalid();
            input.focus();
        });
    }

    form.addEventListener('submit', function (event) {
        if (submitting) {
            event.preventDefault();
            return;
        }

        var file = input.files && input.files[0];
        var problem = validateFile(file);
        if (problem) {
            event.preventDefault();
            markInvalid();
            showError(problem);
            input.focus();
            return;
        }

        clearInvalid();
        setLoading(true);
    });

    window.addEventListener('pageshow', function (event) {
        if (event.persisted) {
            setLoading(false);
            clearInvalid();
            if (input.files && input.files[0]) showSelection(input.files[0]);
            else hideSelection();
        }
    });
})();
