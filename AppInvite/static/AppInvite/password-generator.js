(function () {
    'use strict';

    function generatePassword(length) {
        const characters = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%&*+-=';
        const values = new Uint32Array(length);
        window.crypto.getRandomValues(values);
        return Array.from(values, function (value) {
            return characters[value % characters.length];
        }).join('');
    }

    function addGenerator(passwordField) {
        if (!passwordField || passwordField.dataset.generatorReady === 'true') return;
        passwordField.dataset.generatorReady = 'true';
        const confirmationField = document.getElementById(passwordField.id.replace('password1', 'password2'));
        if (!confirmationField) return;

        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'password-generator-button';
        button.textContent = 'Générer un mot de passe';
        button.addEventListener('click', function () {
            const password = generatePassword(16);
            passwordField.value = password;
            confirmationField.value = password;
            passwordField.dispatchEvent(new Event('input', { bubbles: true }));
            confirmationField.dispatchEvent(new Event('input', { bubbles: true }));
        });
        passwordField.insertAdjacentElement('afterend', button);
    }

    function addVisibilityToggle(passwordField) {
        if (!passwordField || passwordField.dataset.visibilityReady === 'true') return;
        passwordField.dataset.visibilityReady = 'true';
        let button = passwordField.parentElement.querySelector(
            '[data-password-target="' + passwordField.id + '"]'
        );
        if (!button) {
            button = document.createElement('button');
            button.type = 'button';
            button.className = 'password-toggle-button';
            button.dataset.passwordTarget = passwordField.id;
            button.setAttribute('aria-label', 'Afficher le mot de passe');
            button.title = 'Afficher le mot de passe';
            button.innerHTML = '<i class="fas fa-eye"></i>';
            passwordField.insertAdjacentElement('afterend', button);
        }
        button.addEventListener('click', function () {
            const visible = passwordField.type === 'text';
            passwordField.type = visible ? 'password' : 'text';
            const icon = button.querySelector('i');
            if (icon) {
                icon.classList.toggle('fa-eye', visible);
                icon.classList.toggle('fa-eye-slash', !visible);
            }
            button.setAttribute('aria-label', visible ? 'Afficher le mot de passe' : 'Masquer le mot de passe');
            button.title = visible ? 'Afficher le mot de passe' : 'Masquer le mot de passe';
        });
    }

    function init() {
        document.querySelectorAll('input[type="password"]').forEach(addVisibilityToggle);
        document.querySelectorAll('.password-generator-field').forEach(addGenerator);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
}());
