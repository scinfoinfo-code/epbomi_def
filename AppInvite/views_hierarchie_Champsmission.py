"""CRUD des types, stations, régions et zones de champs de mission."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from .form import (
    RegionChampsMissionForm,
    StationChampsMissionForm,
    TypeChampsMissionForm,
    ZoneChampsMissionForm,
)
from .models import (
    ChampsMission,
    RegionChampsMission,
    StationChampsMission,
    TypeChampsMission,
    ZoneChampsMission,
)
from .views import paginer


_NAVIGATION = [
    {'url': 'type_champs_mission_list', 'label': 'Types'},
    {'url': 'champs_mission_list', 'label': 'Champs'},
    {'url': 'station_champs_mission_list', 'label': 'Stations'},
    {'url': 'region_champs_mission_list', 'label': 'Régions'},
    {'url': 'zone_champs_mission_list', 'label': 'Zones'},
]


CONFIGS = {
    'type': {
        'Model': TypeChampsMission,
        'Form': TypeChampsMissionForm,
        'prefix': 'type_champs_mission',
        'form_template': 'type_champs_mission_form.html',  # un template par classe (champs écrits un par un)
        'title': 'Types de champs de mission',
        'singular': 'type de champ',
        'icon': 'fas fa-tags',
        'search_fields': ('lib_type_champ', 'ResponsableTypeChamp', 'ContactResponsableTypeChamps'),
        'order_by': ('lib_type_champ',),
        'columns': (
            ('lib_type_champ', 'Type'),
            ('ResponsableTypeChamp', 'Responsable'),
            ('ContactResponsableTypeChamps', 'Contact'),
        ),
        'children': 'champsmission_set',
        'children_label': 'Champs de mission (et leurs stations, régions et zones)',
    },
    'station': {
        'Model': StationChampsMission,
        'Form': StationChampsMissionForm,
        'prefix': 'station_champs_mission',
        'form_template': 'station_champs_mission_form.html',  # un template par classe (champs écrits un par un)
        'title': 'Stations de champs de mission',
        'singular': 'station',
        'icon': 'fas fa-map-pin',
        'search_fields': (
            'nom_station', 'ResponsableStation', 'ContactResponsableStation',
            'nomchampsmission__nomduchamp', 'nomchampsmission__typedechamp__lib_type_champ',
        ),
        'order_by': ('nom_station',),
        'columns': (
            ('nom_station', 'Station'),
            ('nomchampsmission__nomduchamp', 'Champ de mission'),
            ('ResponsableStation', 'Responsable'),
            ('ContactResponsableStation', 'Contact'),
        ),
        'select_related': ('nomchampsmission__typedechamp',),
        'children': 'regionchampsmission_set',
        'children_label': 'Régions et zones',
        'initial_parent': ('champ', 'nomchampsmission', ChampsMission),
    },
    'region': {
        'Model': RegionChampsMission,
        'Form': RegionChampsMissionForm,
        'prefix': 'region_champs_mission',
        'form_template': 'region_champs_mission_form.html',  # un template par classe (champs écrits un par un)
        'title': 'Régions de champs de mission',
        'singular': 'région',
        'icon': 'fas fa-globe-africa',
        'search_fields': (
            'nom_region', 'ResponsableRegion', 'ContactResponsableRegion',
            'nom_station__nom_station', 'nom_station__nomchampsmission__nomduchamp',
        ),
        'order_by': ('nom_region',),
        'columns': (
            ('nom_region', 'Région'),
            ('nom_station__nom_station', 'Station'),
            ('ResponsableRegion', 'Responsable'),
            ('ContactResponsableRegion', 'Contact'),
        ),
        'select_related': ('nom_station__nomchampsmission__typedechamp',),
        'children': 'zonechampsmission_set',
        'children_label': 'Zones',
        'initial_parent': ('station', 'nom_station', StationChampsMission),
    },
    'zone': {
        'Model': ZoneChampsMission,
        'Form': ZoneChampsMissionForm,
        'prefix': 'zone_champs_mission',
        'form_template': 'zone_champs_mission_form.html',  # un template par classe (champs écrits un par un)
        'title': 'Zones de champs de mission',
        'singular': 'zone',
        'icon': 'fas fa-map-marked-alt',
        'search_fields': (
            'nom_zone', 'ResponsableZone', 'ContactResponsableZone',
            'nom_region__nom_region', 'nom_region__nom_station__nom_station',
        ),
        'order_by': ('nom_zone',),
        'columns': (
            ('nom_zone', 'Zone'),
            ('nom_region__nom_region', 'Région'),
            ('ResponsableZone', 'Responsable'),
            ('ContactResponsableZone', 'Contact'),
        ),
        'select_related': ('nom_region__nom_station__nomchampsmission__typedechamp',),
        'children': None,
        'initial_parent': ('region', 'nom_region', RegionChampsMission),
    },
}


def _urls(config):
    prefix = config['prefix']
    return {
        action: f'{prefix}_{action}'
        for action in ('list', 'create', 'detail', 'update', 'delete')
    }


def _value(obj, path):
    for attribute in path.split('__'):
        obj = getattr(obj, attribute, None)
        if obj is None:
            return ''
    return str(obj)


def _list(request, key):
    config = CONFIGS[key]
    queryset = config['Model'].objects.all()
    if config.get('select_related'):
        queryset = queryset.select_related(*config['select_related'])

    search = request.GET.get('search', '').strip()
    if search:
        condition = Q()
        for field in config['search_fields']:
            condition |= Q(**{f'{field}__icontains': search})
        queryset = queryset.filter(condition)

    objects = paginer(request, queryset.order_by(*config['order_by']))
    rows = [
        {
            'item': obj,
            'cells': [
                {'label': label, 'value': _value(obj, path)}
                for path, label in config['columns']
            ],
        }
        for obj in objects
    ]
    return render(request, 'mission_hierarchy_list.html', {
        'title': config['title'],
        'config': config,
        'urls': _urls(config),
        'navigation': _NAVIGATION,
        'columns': [label for _, label in config['columns']],
        'rows': rows,
        'page_obj': objects,
        'search': search,
    })


def _form(request, key, pk=None, readonly=False):
    config = CONFIGS[key]
    instance = get_object_or_404(config['Model'], pk=pk) if pk is not None else None
    if request.method == 'POST' and not readonly:
        form = config['Form'](request.POST, instance=instance)
        if form.is_valid():
            obj = form.save()
            action = 'mis à jour' if instance else 'créé'
            messages.success(request, f'{config["singular"].capitalize()} « {obj} » {action} avec succès.')
            return redirect(_urls(config)['list'])
    else:
        initial = {}
        initial_parent = config.get('initial_parent')
        if instance is None and initial_parent:
            query_parameter, field_name, parent_model = initial_parent
            parent_pk = request.GET.get(query_parameter)
            if parent_pk:
                parent = get_object_or_404(parent_model, pk=parent_pk)
                initial[field_name] = parent.pk
        form = config['Form'](instance=instance, initial=initial)

    for field in form.fields.values():
        field.widget.attrs.setdefault('class', 'form-control')

    if readonly:
        for field in form.fields.values():
            field.disabled = True

    title = f'Détails : {instance}' if readonly else (
        f'Modifier : {instance}' if instance else f'Ajouter un {config["singular"]}'
    )
    return render(request, config['form_template'], {
        'title': title,
        'config': config,
        'urls': _urls(config),
        'form': form,
        'readonly': readonly,
        'navigation': _NAVIGATION,
    })


def _delete(request, key, pk):
    config = CONFIGS[key]
    obj = get_object_or_404(config['Model'], pk=pk)
    children = getattr(obj, config['children']).all() if config.get('children') else ()
    children_count = children.count() if config.get('children') else 0

    if request.method == 'POST':
        label = str(obj)
        obj.delete()
        messages.success(request, f'{config["singular"].capitalize()} « {label} » supprimé avec succès.')
        return redirect(_urls(config)['list'])

    return render(request, 'mission_hierarchy_confirm_delete.html', {
        'title': config['title'],
        'config': config,
        'urls': _urls(config),
        'object': obj,
        'children_count': children_count,
        'children_label': config.get('children_label', ''),
        'navigation': _NAVIGATION,
    })


def _secured(view):
    return login_required(login_url='connexion')(view)


def _bind_ecriture(action, key):
    """Création / modification / suppression : église centrale ou superutilisateur seulement."""
    from .views import acces_centrale_ou_superuser

    def view(request, *args, **kwargs):
        return action(request, key, *args, **kwargs)
    garde = acces_centrale_ou_superuser(
        "Seule l'église centrale peut modifier la hiérarchie des champs de mission.")
    return _secured(garde(view))


def _bind(action, key):
    def view(request, *args, **kwargs):
        return action(request, key, *args, **kwargs)
    return _secured(view)


type_champs_mission_list = _bind(_list, 'type')
type_champs_mission_create = _bind_ecriture(_form, 'type')
type_champs_mission_detail = _bind(lambda request, key, pk: _form(request, key, pk, readonly=True), 'type')
type_champs_mission_update = _bind_ecriture(_form, 'type')
type_champs_mission_delete = _bind_ecriture(_delete, 'type')

station_champs_mission_list = _bind(_list, 'station')
station_champs_mission_create = _bind_ecriture(_form, 'station')
station_champs_mission_detail = _bind(lambda request, key, pk: _form(request, key, pk, readonly=True), 'station')
station_champs_mission_update = _bind_ecriture(_form, 'station')
station_champs_mission_delete = _bind_ecriture(_delete, 'station')

region_champs_mission_list = _bind(_list, 'region')
region_champs_mission_create = _bind_ecriture(_form, 'region')
region_champs_mission_detail = _bind(lambda request, key, pk: _form(request, key, pk, readonly=True), 'region')
region_champs_mission_update = _bind_ecriture(_form, 'region')
region_champs_mission_delete = _bind_ecriture(_delete, 'region')

zone_champs_mission_list = _bind(_list, 'zone')
zone_champs_mission_create = _bind_ecriture(_form, 'zone')
zone_champs_mission_detail = _bind(lambda request, key, pk: _form(request, key, pk, readonly=True), 'zone')
zone_champs_mission_update = _bind_ecriture(_form, 'zone')
zone_champs_mission_delete = _bind_ecriture(_delete, 'zone')
