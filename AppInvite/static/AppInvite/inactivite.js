/*
 * Déconnexion automatique après inactivité (partie navigateur).
 *
 * Rôle de ce script :
 *   1. Tant que la personne clique ou saisit (un toucher compte comme un clic), il envoie
 *      de temps en temps un « ping » au serveur pour que la session n'expire pas
 *      pendant qu'elle remplit un long formulaire sans changer de page.
 *   2. Si elle n'a rien fait pendant le délai prévu, il la redirige vers
 *      /deconnexion/?motif=inactivite (page de connexion + message explicatif).
 *
 * La vraie sécurité reste côté serveur : la session Django expire d'elle-même après
 * le même délai (SESSION_COOKIE_AGE). Ce script apporte le confort : déconnexion
 * visible immédiatement, et pas de perte de session pour quelqu'un qui travaille.
 *
 * Réglages reçus depuis le gabarit (includes/inactivite.html) :
 *   data-delai        délai d'inactivité en secondes (même valeur que le serveur)
 *   data-ping         URL du ping
 *   data-deconnexion  URL de déconnexion
 */
(function () {
    'use strict';

    var balise = document.currentScript;
    if (!balise) { return; }

    var DELAI = parseInt(balise.getAttribute('data-delai'), 10) * 1000;      // en ms
    var URL_PING = balise.getAttribute('data-ping');
    var URL_DECONNEXION = balise.getAttribute('data-deconnexion');
    if (!(DELAI > 0) || !URL_PING || !URL_DECONNEXION) { return; }

    // Clé partagée entre les onglets : de l'activité dans UN onglet compte pour tous,
    // sinon un onglet resté en arrière-plan déconnecterait l'utilisateur à tort.
    var CLE_STOCKAGE = 'epbomi_derniere_activite';

    // Un ping au plus toutes les 30 s d'activité : la session serveur est donc au pire
    // en retard de 30 s sur l'activité réelle (déconnexion jusqu'à 30 s avant la fin du délai).
    var INTERVALLE_PING = Math.min(30 * 1000, DELAI / 4);
    var INTERVALLE_CONTROLE = Math.min(15 * 1000, DELAI / 4);

    var derniereActivite = Date.now();
    var dernierPing = derniereActivite;   // le chargement de la page vient de prolonger la session
    var deconnexionEnCours = false;

    function ecrireStockage(instant) {
        try { window.localStorage.setItem(CLE_STOCKAGE, String(instant)); } catch (e) { /* stockage bloqué */ }
    }

    function lireStockage() {
        try {
            var valeur = parseInt(window.localStorage.getItem(CLE_STOCKAGE), 10);
            return isNaN(valeur) ? 0 : valeur;
        } catch (e) {
            return 0;
        }
    }

    function derniereActiviteConnue() {
        return Math.max(derniereActivite, lireStockage());
    }

    function deconnecter() {
        if (deconnexionEnCours) { return; }
        deconnexionEnCours = true;
        window.location.replace(URL_DECONNEXION);
    }

    function ping() {
        dernierPing = Date.now();
        fetch(URL_PING, { credentials: 'same-origin', cache: 'no-store' })
            .then(function (reponse) {
                // 401 : la session a déjà expiré côté serveur.
                if (reponse.status === 401) { deconnecter(); }
            })
            .catch(function () { /* réseau coupé : ce n'est pas une raison de déconnecter */ });
    }

    function surActivite() {
        var maintenant = Date.now();
        if (maintenant - derniereActivite < 1000) { return; }   // anti-rafale (frappe rapide…)
        // Délai déjà dépassé (ex. ordinateur sorti de veille) : un mouvement de souris
        // ne doit pas « ressusciter » une session expirée.
        if (maintenant - derniereActiviteConnue() >= DELAI) { deconnecter(); return; }
        derniereActivite = maintenant;
        ecrireStockage(maintenant);
        if (maintenant - dernierPing >= INTERVALLE_PING) { ping(); }
    }

    function controler() {
        if (Date.now() - derniereActiviteConnue() >= DELAI) { deconnecter(); }
    }

    ['mousedown', 'click', 'keydown', 'input', 'change']
        .forEach(function (nom) {
            // capture : attrape aussi le défilement des blocs internes (l'évènement scroll ne « remonte » pas).
            document.addEventListener(nom, surActivite, { passive: true, capture: true });
        });

    // Compare des horodatages au lieu de compter un minuteur : reste exact même si
    // l'onglet est gelé ou l'ordinateur mis en veille.
    window.setInterval(controler, INTERVALLE_CONTROLE);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) { controler(); } });
    window.addEventListener('pageshow', controler);   // retour via le cache « précédent » du navigateur
    window.addEventListener('focus', controler);

    ecrireStockage(derniereActivite);   // le chargement de la page est lui-même une activité
})();
