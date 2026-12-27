document.addEventListener("DOMContentLoaded", function () {

    const dateDebut = document.getElementById("id_anneedebut");
    const dateFin = document.getElementById("id_anneefin");
    const duree = document.getElementById("id_duree");

    function parseDate(valeur) {
        if (!valeur) return null;
        if (valeur.includes("/")) {
            const [jour, mois, annee] = valeur.split("/");
            return new Date(annee, mois - 1, jour);
        }
        return new Date(valeur);
    }

    function calculerDuree() {
        if (dateDebut.value) {
            const debut = parseDate(dateDebut.value);
            const fin = dateFin.value ? parseDate(dateFin.value) : new Date();

            if (fin >= debut) {
                let annees = fin.getFullYear() - debut.getFullYear();
                let mois = fin.getMonth() - debut.getMonth();
                let jours = fin.getDate() - debut.getDate();

                if (jours < 0) {
                    mois--;
                    const moisPrecedent = new Date(fin.getFullYear(), fin.getMonth(), 0);
                    jours += moisPrecedent.getDate();
                }
                if (mois < 0) {
                    annees--;
                    mois += 12;
                }

                let parties = [];
                if (annees > 0) parties.push(`${annees} an(s)`);
                if (mois > 0) parties.push(`${mois} mois`);
                if (annees === 0 && mois === 0) parties.push(`${jours} jour(s)`);

                duree.value = parties.join(" ");
            } else {
                duree.value = "Date invalide";
            }
        } else {
            duree.value = "";
        }
    }

    // Si une date de fin existe déjà (saisie explicite ou pré-remplie via l'édition),
    // on verrouille le champ pour empêcher toute modification ultérieure
    function verrouillerSiFinSaisie() {
        if (dateFin.value) {
            dateFin.setAttribute("readonly", "readonly");
            dateFin.classList.add("bg-light"); // optionnel: indication visuelle
        }
    }

    [dateDebut, dateFin].forEach(champ => {
        champ.addEventListener("change", function () {
            calculerDuree();
            verrouillerSiFinSaisie();
        });
        champ.addEventListener("input", calculerDuree);
    });

    calculerDuree();
    verrouillerSiFinSaisie(); // vérifie aussi au chargement (cas d'une édition)
});