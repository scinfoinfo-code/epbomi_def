/**
 * Noms et prénoms en MAJUSCULES pendant la saisie.
 *
 * S'applique à tout <input> portant l'attribut data-majuscule (posé côté
 * Python par NomsEnMajusculesMixin dans form.py). Le serveur remet de toute
 * façon la valeur en majuscules avant l'enregistrement : ce script ne sert
 * qu'à ce que l'utilisateur voie les majuscules en tapant.
 */
(function () {
  function enMajuscules(champ) {
    var avant = champ.value;
    var apres = avant.toUpperCase();
    if (avant === apres) return;
    var debut = champ.selectionStart;
    var fin = champ.selectionEnd;
    champ.value = apres;
    // Remet le curseur où il était (sinon il sauterait en fin de zone).
    try { champ.setSelectionRange(debut, fin); } catch (e) { /* type sans sélection */ }
  }

  function nettoyer(champ) {
    // En quittant la zone : espaces superflus supprimés + majuscules.
    champ.value = champ.value.replace(/\s+/g, ' ').trim().toUpperCase();
  }

  function attacher(racine) {
    var champs = (racine || document).querySelectorAll('input[data-majuscule]');
    Array.prototype.forEach.call(champs, function (champ) {
      if (champ.getAttribute('data-majuscule-actif')) return;
      champ.setAttribute('data-majuscule-actif', '1');
      champ.addEventListener('input', function (e) {
        if (e.isComposing) return; // saisie par méthode de saisie (IME) en cours
        enMajuscules(champ);
      });
      champ.addEventListener('blur', function () { nettoyer(champ); });
      enMajuscules(champ); // valeur déjà présente à l'ouverture (modification)
    });
  }

  // Autres champs texte : PREMIÈRE lettre en majuscule (le reste est laissé tel quel).
  function premiereMajuscule(champ) {
    var v = champ.value;
    var m = v.match(/^\s*(\S)/);
    if (!m) return v;
    var i = v.indexOf(m[1]);
    var maj = m[1].toUpperCase();
    if (maj.length !== 1 || maj === m[1]) return v;
    return v.slice(0, i) + maj + v.slice(i + 1);
  }

  function attacherPremiere(racine) {
    var champs = (racine || document).querySelectorAll('input[data-premiere-majuscule], textarea[data-premiere-majuscule]');
    Array.prototype.forEach.call(champs, function (champ) {
      if (champ.getAttribute('data-premiere-actif')) return;
      champ.setAttribute('data-premiere-actif', '1');
      function appliquer() {
        var apres = premiereMajuscule(champ);
        if (apres === champ.value) return;
        var debut = champ.selectionStart, fin = champ.selectionEnd;
        champ.value = apres;
        try { champ.setSelectionRange(debut, fin); } catch (e) { /* type sans sélection */ }
      }
      champ.addEventListener('input', function (e) { if (!e.isComposing) appliquer(); });
      champ.addEventListener('blur', appliquer);
      appliquer();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { attacherPremiere(); });
  } else {
    attacherPremiere();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { attacher(); });
  } else {
    attacher();
  }
})();
