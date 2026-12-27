(function () {
    'use strict';

    /* ---------------------------------------------------------------------
       Password visibility controls
       --------------------------------------------------------------------- */

    document.querySelectorAll('[data-password-toggle]').forEach(function (button) {
        var targetId = button.getAttribute('aria-controls');
        var input = targetId ? document.getElementById(targetId) : null;
        if (!input) {
            var wrap = button.closest('.auth-input-wrap');
            input = wrap ? wrap.querySelector('input') : null;
        }
        if (!input) return;

        var label = button.querySelector('[data-password-toggle-label]');

        function syncState() {
            var visible = input.type === 'text';
            button.setAttribute('aria-pressed', String(visible));
            button.setAttribute('aria-label', visible ? 'Hide password' : 'Show password');
            button.setAttribute('title', visible ? 'Hide password' : 'Show password');
            if (label) label.textContent = visible ? 'Hide' : 'Show';
        }

        button.addEventListener('click', function () {
            input.type = input.type === 'password' ? 'text' : 'password';
            syncState();
            input.focus({ preventScroll: true });
        });

        syncState();
    });

    /* ---------------------------------------------------------------------
       Register password confirmation validation
       --------------------------------------------------------------------- */

    var registerForm = document.querySelector('[data-auth-register-form]');
    var passwordInput = registerForm ? registerForm.querySelector('input[name="password"]') : null;
    var confirmInput = registerForm ? registerForm.querySelector('input[name="confirm_password"]') : null;
    var matchError = registerForm ? registerForm.querySelector('[data-password-match-error]') : null;

    function clearMatchError() {
        if (matchError) matchError.textContent = '';
        if (confirmInput) confirmInput.removeAttribute('aria-invalid');
    }

    function checkPasswordMatch() {
        if (!passwordInput || !confirmInput) return true;
        if (passwordInput.value === confirmInput.value) {
            clearMatchError();
            return true;
        }
        if (matchError) matchError.textContent = 'Passwords do not match. Please re-enter them.';
        confirmInput.setAttribute('aria-invalid', 'true');
        confirmInput.focus();
        return false;
    }

    if (passwordInput && confirmInput) {
        passwordInput.addEventListener('input', clearMatchError);
        confirmInput.addEventListener('input', clearMatchError);
    }

    /* ---------------------------------------------------------------------
       Submit loading state (prevents accidental double submission)
       --------------------------------------------------------------------- */

    function setLoading(form, isLoading) {
        var button = form.querySelector('[data-auth-submit]');
        if (!button) return;

        if (!button.dataset.defaultLabel) {
            button.dataset.defaultLabel = button.textContent.trim();
        }

        if (isLoading) {
            button.disabled = true;
            button.classList.add('is-loading');
            button.textContent = button.dataset.loadingText || 'Please wait...';
            form.classList.add('is-loading');
            form.setAttribute('aria-busy', 'true');
        } else {
            button.disabled = false;
            button.classList.remove('is-loading');
            button.textContent = button.dataset.defaultLabel;
            form.classList.remove('is-loading');
            form.removeAttribute('aria-busy');
        }
    }

    document.querySelectorAll('[data-auth-form]').forEach(function (form) {
        var submitting = false;
        var button = form.querySelector('[data-auth-submit]');

        if (button && button.dataset.loadingText && !button.dataset.defaultLabel) {
            button.dataset.defaultLabel = button.textContent.trim();
        }

        form.addEventListener('submit', function (event) {
            if (form.hasAttribute('data-auth-register-form') && !checkPasswordMatch()) {
                event.preventDefault();
                return;
            }

            if (submitting) {
                event.preventDefault();
                return;
            }

            if (typeof form.checkValidity === 'function' && !form.checkValidity()) {
                return;
            }

            submitting = true;
            if (button) {
                button.dataset.defaultLabel = button.textContent.trim();
            }
            setLoading(form, true);
        });

        window.addEventListener('pageshow', function (event) {
            if (event.persisted) {
                submitting = false;
                setLoading(form, false);
            }
        });
    });
})();
