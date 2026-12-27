/**
 * Calculateur d'âge pour les formulaires contenant date_nais.
 * Il remplit automatiquement le champ âge correspondant lorsque la date de naissance est renseignée.
 */
(function() {
  /**
   * Calcule l'âge à partir d'une date de naissance.
   * Accepte les formats JJ/MM/AAAA et YYYY-MM-DD.
   */
  function calculateAge(dateStr) {
    if (!dateStr) return '';

    let day, month, year;

    // Détection du format JJ/MM/AAAA
    if (dateStr.includes('/')) {
      const parts = dateStr.split('/');
      if (parts.length !== 3) return '';
      day = parseInt(parts[0], 10);
      month = parseInt(parts[1], 10);
      year = parseInt(parts[2], 10);

    // Détection du format YYYY-MM-DD
    } else if (dateStr.includes('-')) {
      const parts = dateStr.split('-');
      if (parts.length !== 3) return '';
      year = parseInt(parts[0], 10);
      month = parseInt(parts[1], 10);
      day = parseInt(parts[2], 10);
    } else {
      return '';
    }

    // Validation simple des valeurs de date
    if (isNaN(day) || isNaN(month) || isNaN(year) ||
        day < 1 || day > 31 || month < 1 || month > 12 ||
        year < 1900 || year > 2100) {
      return '';
    }

    // Calcul de l'âge en tenant compte du mois et du jour
    const birthDate = new Date(year, month - 1, day);
    const today = new Date();
    let age = today.getFullYear() - birthDate.getFullYear();
    const monthDiff = today.getMonth() - birthDate.getMonth();

    if (monthDiff < 0 || (monthDiff === 0 && today.getDate() < birthDate.getDate())) {
      age -= 1;
    }

    return age >= 0 ? age : '';
  }

  /**
   * Attache le calculateur d'âge aux champs de date et âge du formulaire.
   */
  function attachAgeCalculator() {
    // Sélection du champ de date de naissance
    const dateNais = document.querySelector('[name="date_nais"]');
    if (!dateNais) return;

    // Sélection de tous les champs âge possibles
    const ageFields = document.querySelectorAll(
      'input[name="age_inv"], input[name="age"], input[name="age_enftleg"], input[name="age_enftprot"], input[name="agepst"], input[name="age_enfant"], input[name="age_enf"]'
    );
    if (!ageFields.length) return;

    // Verrouille les champs âge pour éviter toute saisie manuelle
    ageFields.forEach(field => {
      field.readOnly = true;
      field.tabIndex = -1;
      field.style.backgroundColor = '#e9ecef';
      field.style.cursor = 'not-allowed';
      field.style.color = '#495057';
      field.style.opacity = '1';
    });

    // Fonction de mise à jour de l'âge
    const updateAge = function() {
      const age = calculateAge(dateNais.value);
      ageFields.forEach(field => {
        field.value = age;
      });
    };

    // Mise à jour lorsque l'utilisateur modifie la date de naissance
    dateNais.addEventListener('change', updateAge);
    dateNais.addEventListener('blur', updateAge);
    dateNais.addEventListener('input', function() {
      if (this.value.length === 10) {
        updateAge();
      }
    });

    // Calcul initial si la date est déjà présente au chargement
    if (dateNais.value) {
      updateAge();
    }
  }

  /**
   * Ancienneté du pasteur : années complètes écoulées depuis la date de
   * prise de fonction. Le champ est en lecture seule ; la valeur définitive
   * est recalculée côté serveur (PasteurForm.save).
   */
  function attachAncienneteCalculator() {
    const datePrise = document.querySelector('[name="date_prise_fonction"]');
    const anciennete = document.querySelector('input[name="anciennete_txt"]');
    if (!datePrise || !anciennete) return;

    anciennete.readOnly = true;
    anciennete.tabIndex = -1;
    anciennete.style.backgroundColor = '#e9ecef';
    anciennete.style.cursor = 'not-allowed';

    const update = function() {
      const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec((datePrise.value || '').trim());
      if (!m) { anciennete.value = '0 mois'; return; }
      const d = new Date(+m[3], +m[2] - 1, +m[1]), t = new Date();
      let total = (t.getFullYear() - d.getFullYear()) * 12 + t.getMonth() - d.getMonth()
                  - (t.getDate() < d.getDate() ? 1 : 0);
      if (total < 0) total = 0;
      const a = Math.floor(total / 12), mo = total % 12, p = [];
      if (a) p.push(a + (a > 1 ? ' ans' : ' an'));
      if (mo) p.push(mo + ' mois');
      anciennete.value = p.join(' ') || '0 mois';
    };
    datePrise.addEventListener('change', update);
    datePrise.addEventListener('blur', update);
    datePrise.addEventListener('input', function() {
      if (this.value.length === 10) update();
    });
    if (datePrise.value) update();
  }

  function init() {
    attachAgeCalculator();
    attachAncienneteCalculator();
  }

  // Exécute l'attachement au bon moment du chargement de la page
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
