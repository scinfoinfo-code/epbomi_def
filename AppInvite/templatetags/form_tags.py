from django import template

register = template.Library()

@register.filter(name='add_class')
def add_class(field, css_class):
    """Ajoute une classe CSS à un champ de formulaire Django."""
    existing_classes = field.field.widget.attrs.get('class', '')
    if existing_classes:
        css_class = f"{existing_classes} {css_class}"
    return field.as_widget(attrs={**field.field.widget.attrs, 'class': css_class})


@register.simple_tag
def grouper_champs(form, sections=''):
    """Répartit les champs visibles d'un formulaire en blocs (« section-card »).

    `sections` : "Titre|icone|champ1,champ2;Titre2|icone|champ3". Les champs
    non cités sont regroupés dans un dernier bloc « Autres informations »
    (aucun champ n'est jamais perdu). Sans `sections`, un seul bloc
    « Informations » contient tous les champs.
    """
    from django import forms as dj_forms

    visibles = {bf.name: bf for bf in form.visible_fields()}
    utilises = set()
    groupes = []

    def colonne(bf):
        if isinstance(bf.field.widget, dj_forms.Textarea):
            return 'col-12'
        return 'col-12 col-md-6 col-lg-4'

    for bloc in filter(None, (b.strip() for b in (sections or '').split(';'))):
        morceaux = [m.strip() for m in bloc.split('|')]
        if len(morceaux) != 3:
            continue
        titre, icone, noms = morceaux
        champs = []
        for nom in (n.strip() for n in noms.split(',')):
            if nom in visibles and nom not in utilises:
                utilises.add(nom)
                champs.append({'field': visibles[nom], 'col': colonne(visibles[nom])})
        if champs:
            groupes.append({'titre': titre, 'icone': icone, 'champs': champs})

    restants = [
        {'field': bf, 'col': colonne(bf)}
        for nom, bf in visibles.items() if nom not in utilises
    ]
    if restants:
        if groupes:
            groupes.append({'titre': 'Autres informations', 'icone': 'fas fa-ellipsis-h', 'champs': restants})
        else:
            groupes.append({'titre': 'Informations', 'icone': 'fas fa-file-alt', 'champs': restants})
    return groupes
