// date-mask.js

document.addEventListener("DOMContentLoaded", function () {

    // Sélectionne tous les champs de date : soit par leur name, soit par la classe .date-mask
    const dateInputs = document.querySelectorAll("input[name*='date'], .date-mask");

    dateInputs.forEach(function(input) {

        input.setAttribute("placeholder", "JJ/MM/AAAA");
        input.setAttribute("maxlength", "10");

        input.addEventListener("input", function () {
            let value = input.value.replace(/\D/g, '');

            if (value.length > 2) value = value.slice(0, 2) + '/' + value.slice(2);
            if (value.length > 5) value = value.slice(0, 5) + '/' + value.slice(5, 9);
            if (dateInputs.length === 0) return;

            input.value = value;
        });

    });

});
/* ════════════════════════════════════════════════════════════════
   4. CALCUL AUTOMATIQUE DE L'ÂGE
   ════════════════════════════════════════════════════════════════ */
const dateNaisInput = document.querySelector('[name="date_nais"]');
const ageInput = document.querySelector('[name="age_inv"]');

if (dateNaisInput && ageInput) {
  function calculateAge(dateStr) {
    // Parse JJ/MM/AAAA format
    const parts = dateStr.split('/');
    if (parts.length !== 3) return '';
    
    const day = parseInt(parts[0], 10);
    const month = parseInt(parts[1], 10);
    const year = parseInt(parts[2], 10);
    
    // Validation basique
    if (isNaN(day) || isNaN(month) || isNaN(year) || 
        day < 1 || day > 31 || month < 1 || month > 12 || year < 1900 || year > 2100) {
      return '';
    }
    
    const birthDate = new Date(year, month - 1, day);
    const today = new Date();
    
    let age = today.getFullYear() - birthDate.getFullYear();
    const monthDiff = today.getMonth() - birthDate.getMonth();
    
    if (monthDiff < 0 || (monthDiff === 0 && today.getDate() < birthDate.getDate())) {
      age--;
    }
    
    return age >= 0 ? age : '';
  }
  
  dateNaisInput.addEventListener('change', function() {
    if (this.value && this.value.length === 10) {
      ageInput.value = calculateAge(this.value);
    }
  });
  
  // Calculer l'âge au chargement si une date existe
  if (dateNaisInput.value && dateNaisInput.value.length === 10) {
    ageInput.value = calculateAge(dateNaisInput.value);
  }
}
